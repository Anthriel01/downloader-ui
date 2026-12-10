"""YouTube channel "Popular" videos - logic copied from the user script
``youtube_popular_videos.py`` (read-only source in C:/Project/referances/downloader-ui/).

Refactored only as needed: no CLI / argv / print, optional progress + cancellation hooks,
injectable HTTP session. Parsing behaviour is unchanged.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote, urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

# YouTube EU/TR onay (consent) ekranını atlamak için standart anonim çerez
DEFAULT_COOKIES = {
    "SOCS": "CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg",
    "PREF": "hl=en&gl=US",
}

CHANNEL_TAB_SEGMENTS = {
    "featured",
    "videos",
    "shorts",
    "streams",
    "live",
    "releases",
    "playlists",
    "community",
    "posts",
    "channels",
    "about",
    "store",
    "podcasts",
    "courses",
    "search",
}

POPULAR_LABELS = {
    "popular",
    "most popular",
    "popüler",
    "en popüler",
}


@dataclass(frozen=True)
class VideoItem:
    video_id: str
    title: str
    views_text: str
    view_count: int

    @property
    def url(self) -> str:
        return f"https://www.youtube.com/watch?v={self.video_id}"


class YouTubeFetchError(RuntimeError):
    """YouTube verisi alınırken oluşan hatalar."""


def normalize_channel_videos_url(raw_url: str) -> str:
    """
    Farklı formatlardaki YouTube kanal linklerini
    https://www.youtube.com/<kanal>/videos formatına dönüştürür.
    """
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Channel link must not be empty.")

    # Doğrudan @handle verildiyse
    if cleaned.startswith("@"):
        handle = cleaned.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
        return f"https://www.youtube.com/{quote(handle, safe='@._-')}/videos"

    if not re.match(r"^https?://", cleaned, flags=re.IGNORECASE):
        cleaned = "https://" + cleaned

    parsed = urlparse(cleaned)
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]

    valid_hosts = {"youtube.com", "m.youtube.com", "music.youtube.com"}
    if host not in valid_hosts:
        raise ValueError(
            f"Not a valid YouTube channel link: {raw_url}\n"
            "Example: https://www.youtube.com/@channelname or https://www.youtube.com/channel/UC..."
        )

    segments = [seg for seg in parsed.path.split("/") if seg]
    if not segments:
        raise ValueError(f"No channel found in the link: {raw_url}")

    first = segments[0].lower()
    if first in {"watch", "playlist", "shorts", "feed", "results", "clip"}:
        raise ValueError(
            "This is a video or playlist link; please give a YouTube CHANNEL link.\n"
            "Example: https://www.youtube.com/@channelname"
        )

    if segments[0].startswith("@"):
        base_segments = [segments[0]]
    elif first in {"channel", "c", "user"}:
        if len(segments) < 2:
            raise ValueError(f"Incomplete channel link: {raw_url}")
        base_segments = segments[:2]
    else:
        # Eski özel kanal URL'leri: youtube.com/TED veya youtube.com/TED/videos
        base_segments = [segments[0]]
        if len(segments) >= 2 and segments[1].lower() not in CHANNEL_TAB_SEGMENTS:
            raise ValueError(f"Unsupported YouTube link format: {raw_url}")

    encoded_path = "/".join(quote(seg, safe="@%._-") for seg in base_segments)
    return f"https://www.youtube.com/{encoded_path}/videos"


def _extract_json_after_marker(text: str, markers: list[str]) -> dict[str, Any] | None:
    """HTML içinden belirtilen JS atamasından sonraki ilk JSON nesnesini çıkarır."""
    decoder = json.JSONDecoder()
    for marker in markers:
        pos = 0
        while True:
            idx = text.find(marker, pos)
            if idx == -1:
                break
            brace_idx = text.find("{", idx + len(marker))
            if brace_idx == -1:
                break
            try:
                obj, _ = decoder.raw_decode(text, brace_idx)
                if isinstance(obj, dict):
                    return obj
            except json.JSONDecodeError:
                pass
            pos = idx + len(marker)
    return None


def _extract_ytcfg(html: str) -> dict[str, Any]:
    """Sayfadaki tüm ytcfg.set({...}) çağrılarını birleştirerek çıkarır."""
    decoder = json.JSONDecoder()
    merged: dict[str, Any] = {}
    marker = "ytcfg.set("
    pos = 0
    while True:
        idx = html.find(marker, pos)
        if idx == -1:
            break
        start = idx + len(marker)
        while start < len(html) and html[start].isspace():
            start += 1
        if start < len(html) and html[start] == "{":
            try:
                obj, end = decoder.raw_decode(html, start)
                if isinstance(obj, dict):
                    merged.update(obj)
                pos = end
                continue
            except json.JSONDecodeError:
                pass
        pos = idx + len(marker)
    return merged


def _get_text(obj: Any) -> str:
    """YouTube metin alanlarını (str, content, simpleText veya runs) düz metne çevirir."""
    if isinstance(obj, str):
        return obj.strip()
    if not isinstance(obj, dict):
        return ""
    if "content" in obj and isinstance(obj["content"], str):
        return obj["content"].strip()
    if "simpleText" in obj and isinstance(obj["simpleText"], str):
        return obj["simpleText"].strip()
    runs = obj.get("runs")
    if isinstance(runs, list):
        return "".join(r.get("text", "") for r in runs if isinstance(r, dict)).strip()
    return ""


def parse_view_count(views_text: str) -> int:
    """'1,234,567 views', '3.9 million views', '1.5M', '12 B görüntüleme' gibi metinleri tam sayıya çevirir."""
    if not views_text:
        return 0
    text = views_text.strip().lower()
    if "no views" in text or "görüntüleme yok" in text:
        return 0

    match = re.search(
        r"([\d.,]+)\s*(thousand|million|billion|bin|milyon|milyar|mn|mr|bn|k|m|b)?\b",
        text,
    )
    if not match:
        return 0

    num_str = match.group(1)
    suffix = (match.group(2) or "").lower()

    multipliers = {
        "": 1,
        "k": 1_000,
        "thousand": 1_000,
        "bin": 1_000,
        "m": 1_000_000,
        "mn": 1_000_000,
        "million": 1_000_000,
        "milyon": 1_000_000,
        "mr": 1_000_000_000,
        "bn": 1_000_000_000,
        "billion": 1_000_000_000,
        "milyar": 1_000_000_000,
        # 'b' İngilizce'de milyar (billion), Türkçe'de bin olabilir; bağlama göre belirle
        "b": 1_000 if "görüntüleme" in text else 1_000_000_000,
    }
    mult = multipliers.get(suffix, 1)

    if mult == 1:
        digits = re.sub(r"[^\d]", "", num_str)
        return int(digits) if digits else 0

    if "," in num_str and "." in num_str:
        num_str = num_str.replace(",", "")
    elif "," in num_str:
        num_str = num_str.replace(",", ".")

    try:
        return int(float(num_str) * mult)
    except ValueError:
        return 0


def _find_key_recursive(obj: Any, target_key: str) -> Any:
    if isinstance(obj, dict):
        if target_key in obj:
            return obj[target_key]
        for value in obj.values():
            found = _find_key_recursive(value, target_key)
            if found is not None:
                return found
    elif isinstance(obj, list):
        for item in obj:
            found = _find_key_recursive(item, target_key)
            if found is not None:
                return found
    return None


def _get_selected_videos_tab(yt_initial_data: dict[str, Any]) -> dict[str, Any]:
    tabs = (
        yt_initial_data.get("contents", {})
        .get("twoColumnBrowseResultsRenderer", {})
        .get("tabs", [])
    )
    for tab in tabs:
        renderer = tab.get("tabRenderer")
        if isinstance(renderer, dict) and renderer.get("selected"):
            return renderer
    for tab in tabs:
        renderer = tab.get("tabRenderer")
        if isinstance(renderer, dict):
            url = (
                renderer.get("endpoint", {})
                .get("commandMetadata", {})
                .get("webCommandMetadata", {})
                .get("url", "")
            )
            if url.endswith("/videos"):
                return renderer
    return yt_initial_data


def _find_popular_chip_info(tab_data: dict[str, Any]) -> tuple[str | None, bool]:
    """
    'Popular' (Popüler) sıralama çipinin continuation token'ını bulur.
    Hem güncel chipBarViewModel hem de eski feedFilterChipBarRenderer yapısını destekler.
    Dönüş: (continuation_token, already_selected)
    """
    def extract_token(chip_obj: dict[str, Any]) -> str | None:
        cmd = _find_key_recursive(chip_obj, "continuationCommand")
        if isinstance(cmd, dict) and isinstance(cmd.get("token"), str):
            return cmd["token"]
        return None

    def match_chips(chip_items: list[tuple[str, bool, dict[str, Any]]]) -> tuple[str | None, bool]:
        # 1. Öncelik: Etikete göre eşleştir ("Popular", "Popüler", vb.)
        for label, is_selected, chip_obj in chip_items:
            low = label.lower()
            if low in POPULAR_LABELS or "popular" in low or "popüler" in low:
                if is_selected:
                    return None, True
                return extract_token(chip_obj), False

        # 2. Yedek: Dil farklıysa standart sıra [Latest, Popular, Oldest] -> 2. çip (index 1)
        if len(chip_items) >= 2 and chip_items[0][1]:
            token = extract_token(chip_items[1][2])
            if token:
                return token, False

        return None, False

    # Güncel YouTube yapısı: chipBarViewModel -> chips -> chipViewModel
    chip_bar_vm = _find_key_recursive(tab_data, "chipBarViewModel")
    if isinstance(chip_bar_vm, dict) and isinstance(chip_bar_vm.get("chips"), list):
        parsed_chips: list[tuple[str, bool, dict[str, Any]]] = []
        for entry in chip_bar_vm["chips"]:
            cvm = entry.get("chipViewModel") if isinstance(entry, dict) else None
            if isinstance(cvm, dict):
                label = _get_text(cvm.get("text")) or _get_text(cvm.get("accessibilityLabel"))
                parsed_chips.append((label, bool(cvm.get("selected")), cvm))
        if parsed_chips:
            return match_chips(parsed_chips)

    # Eski YouTube yapısı: feedFilterChipBarRenderer -> contents -> chipCloudChipRenderer
    chip_bar = _find_key_recursive(tab_data, "feedFilterChipBarRenderer")
    if isinstance(chip_bar, dict) and isinstance(chip_bar.get("contents"), list):
        parsed_chips = []
        for entry in chip_bar["contents"]:
            ccr = entry.get("chipCloudChipRenderer") if isinstance(entry, dict) else None
            if isinstance(ccr, dict):
                label = _get_text(ccr.get("text"))
                parsed_chips.append((label, bool(ccr.get("isSelected")), ccr))
        if parsed_chips:
            return match_chips(parsed_chips)

    return None, False


def _parse_video_renderer(vr: dict[str, Any]) -> VideoItem | None:
    video_id = vr.get("videoId")
    if not isinstance(video_id, str) or not video_id:
        return None
    title = _get_text(vr.get("title"))
    views_text = _get_text(vr.get("viewCountText")) or _get_text(vr.get("shortViewCountText"))
    return VideoItem(
        video_id=video_id,
        title=title,
        views_text=views_text,
        view_count=parse_view_count(views_text),
    )


def _parse_lockup_view_model(lvm: dict[str, Any]) -> VideoItem | None:
    """YouTube'un güncel lockupViewModel video kartlarını ayrıştırır."""
    content_type = lvm.get("contentType")
    if content_type and content_type != "LOCKUP_CONTENT_TYPE_VIDEO":
        return None

    video_id = lvm.get("contentId")
    if not isinstance(video_id, str) or not video_id:
        watch_ep = _find_key_recursive(lvm, "watchEndpoint")
        if isinstance(watch_ep, dict) and isinstance(watch_ep.get("videoId"), str):
            video_id = watch_ep["videoId"]
        else:
            return None

    meta_vm = lvm.get("metadata", {}).get("lockupMetadataViewModel", {})
    title = _get_text(meta_vm.get("title"))

    views_text = ""
    rows = (
        meta_vm.get("metadata", {})
        .get("contentMetadataViewModel", {})
        .get("metadataRows", [])
    )
    if isinstance(rows, list):
        for row in rows:
            parts = row.get("metadataParts", []) if isinstance(row, dict) else []
            for part in parts:
                if not isinstance(part, dict):
                    continue
                acc_label = part.get("accessibilityLabel") or ""
                part_text = _get_text(part.get("text"))
                icon_name = (part.get("leadingIcon") or {}).get("name", "")
                low_acc = acc_label.lower()
                low_txt = part_text.lower()
                if (
                    icon_name == "PLAY_ARROW_OUTLINED"
                    or "view" in low_acc
                    or "görüntüleme" in low_acc
                    or "view" in low_txt
                    or "görüntüleme" in low_txt
                ):
                    views_text = acc_label or part_text
                    break
            if views_text:
                break

    return VideoItem(
        video_id=video_id,
        title=title,
        views_text=views_text,
        view_count=parse_view_count(views_text),
    )


def _extract_items_and_continuation(items: list[Any]) -> tuple[list[VideoItem], str | None]:
    """Grid / continuation item listesinden videoları ve sonraki sayfa token'ını çıkarır."""
    videos: list[VideoItem] = []
    next_token: str | None = None

    for item in items:
        if not isinstance(item, dict):
            continue

        # Güncel YouTube video öğesi: richItemRenderer -> content -> lockupViewModel
        rich_content = item.get("richItemRenderer", {}).get("content", {})
        if isinstance(rich_content, dict) and isinstance(rich_content.get("lockupViewModel"), dict):
            parsed = _parse_lockup_view_model(rich_content["lockupViewModel"])
            if parsed is not None:
                videos.append(parsed)
            continue

        if isinstance(item.get("lockupViewModel"), dict):
            parsed = _parse_lockup_view_model(item["lockupViewModel"])
            if parsed is not None:
                videos.append(parsed)
            continue

        # Klasik YouTube video öğesi: videoRenderer / gridVideoRenderer
        vr = (
            (rich_content.get("videoRenderer") if isinstance(rich_content, dict) else None)
            or item.get("gridVideoRenderer")
            or item.get("videoRenderer")
        )
        if isinstance(vr, dict):
            parsed = _parse_video_renderer(vr)
            if parsed is not None:
                videos.append(parsed)
            continue

        # Sonraki sayfa continuation öğesi
        cont_item = item.get("continuationItemRenderer")
        if isinstance(cont_item, dict):
            token = (
                cont_item.get("continuationEndpoint", {})
                .get("continuationCommand", {})
                .get("token")
            )
            if not token:
                cmd = _find_key_recursive(cont_item, "continuationCommand")
                if isinstance(cmd, dict):
                    token = cmd.get("token")
            if isinstance(token, str) and token:
                next_token = token

    return videos, next_token


def _extract_from_browse_response(data: dict[str, Any]) -> tuple[list[VideoItem], str | None]:
    """/youtubei/v1/browse yanıtından videoları ve sonraki sayfa token'ını çıkarır."""
    videos: list[VideoItem] = []
    next_token: str | None = None

    actions = data.get("onResponseReceivedActions", [])
    if not isinstance(actions, list):
        return videos, next_token

    for action in actions:
        if not isinstance(action, dict):
            continue
        cont_items = (
            action.get("reloadContinuationItemsCommand", {}).get("continuationItems")
            or action.get("appendContinuationItemsAction", {}).get("continuationItems")
        )
        if isinstance(cont_items, list):
            batch_videos, batch_token = _extract_items_and_continuation(cont_items)
            videos.extend(batch_videos)
            if batch_token:
                next_token = batch_token

    return videos, next_token


def _extract_initial_tab_videos(tab_data: dict[str, Any]) -> tuple[list[VideoItem], str | None]:
    rich_grid = _find_key_recursive(tab_data, "richGridRenderer")
    if isinstance(rich_grid, dict) and isinstance(rich_grid.get("contents"), list):
        return _extract_items_and_continuation(rich_grid["contents"])

    grid = _find_key_recursive(tab_data, "gridRenderer")
    if isinstance(grid, dict) and isinstance(grid.get("items"), list):
        return _extract_items_and_continuation(grid["items"])

    return [], None


def _build_innertube_context(ytcfg: dict[str, Any]) -> dict[str, Any]:
    raw_ctx = ytcfg.get("INNERTUBE_CONTEXT")
    if isinstance(raw_ctx, dict) and isinstance(raw_ctx.get("client"), dict):
        client = dict(raw_ctx["client"])
        client.setdefault("clientName", "WEB")
        client.setdefault("hl", "en")
        client.setdefault("gl", "US")
        return {"client": client}

    client_version = ytcfg.get("INNERTUBE_CLIENT_VERSION") or "2.20260101.00.00"
    client: dict[str, Any] = {
        "clientName": "WEB",
        "clientVersion": client_version,
        "hl": "en",
        "gl": "US",
    }
    visitor_data = ytcfg.get("VISITOR_DATA")
    if isinstance(visitor_data, str) and visitor_data:
        client["visitorData"] = visitor_data
    return {"client": client}


def _post_browse(
    session: requests.Session,
    token: str,
    context: dict[str, Any],
    api_key: str | None,
    referer: str,
    timeout: int = 25,
) -> dict[str, Any]:
    url = "https://www.youtube.com/youtubei/v1/browse"
    params: dict[str, str] = {"prettyPrint": "false"}
    if api_key:
        params["key"] = api_key

    client = context.get("client", {})
    headers = {
        "Content-Type": "application/json",
        "Origin": "https://www.youtube.com",
        "Referer": referer,
        "X-YouTube-Client-Name": "1",
        "X-YouTube-Client-Version": str(client.get("clientVersion", "")),
    }
    if client.get("visitorData"):
        headers["X-Goog-Visitor-Id"] = str(client["visitorData"])

    payload = {
        "context": context,
        "continuation": token,
    }

    last_error: Exception | None = None
    for attempt in range(3):
        try:
            resp = session.post(url, params=params, json=payload, headers=headers, timeout=timeout)
            if resp.status_code in {429, 500, 502, 503, 504} and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            resp.raise_for_status()
            return resp.json()
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1.0 * (attempt + 1))
                continue
            break

    raise YouTubeFetchError(f"YouTube InnerTube API request failed: {last_error}")


class FetchCancelled(Exception):
    """Raised between pages when ``cancelled()`` returns True."""


def fetch_popular_videos(
    channel_url: str,
    count: int,
    timeout: int = 25,
    *,
    on_progress: Callable[[int, int], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    session: requests.Session | None = None,
) -> tuple[str, list[VideoItem]]:
    """
    Verilen YouTube kanalının en popüler `count` videosunu döndürür.

    Dönüş:
        (kanal_adi, [VideoItem, ...])
    """
    if count <= 0:
        raise ValueError("Video count must be 1 or greater.")

    videos_url = normalize_channel_videos_url(channel_url)

    def check_cancelled() -> None:
        if cancelled is not None and cancelled():
            raise FetchCancelled()

    def report() -> None:
        if on_progress is not None:
            on_progress(min(len(collected), count), count)
        check_cancelled()

    session = session or requests.Session()
    session.headers.update(
        {
            "User-Agent": USER_AGENT,
            "Accept-Language": "en-US,en;q=0.9",
        }
    )
    session.cookies.update(DEFAULT_COOKIES)

    try:
        resp = session.get(videos_url, timeout=timeout)
        if resp.status_code == 404:
            raise YouTubeFetchError(f"Channel not found (404): {videos_url}")
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise YouTubeFetchError(f"Could not reach the channel page: {exc}") from exc

    html = resp.text
    yt_initial_data = _extract_json_after_marker(
        html,
        [
            "var ytInitialData = ",
            'window["ytInitialData"] = ',
            "ytInitialData = ",
        ],
    )
    if yt_initial_data is None:
        raise YouTubeFetchError(
            "Could not parse YouTube page data (ytInitialData). "
            "Check the link or your internet connection."
        )

    channel_title = (
        yt_initial_data.get("metadata", {})
        .get("channelMetadataRenderer", {})
        .get("title")
        or urlparse(videos_url).path.strip("/").split("/")[0]
    )

    ytcfg = _extract_ytcfg(html)
    api_key = ytcfg.get("INNERTUBE_API_KEY") if isinstance(ytcfg.get("INNERTUBE_API_KEY"), str) else None
    context = _build_innertube_context(ytcfg)

    tab_data = _get_selected_videos_tab(yt_initial_data)
    popular_token, already_popular = _find_popular_chip_info(tab_data)

    collected: list[VideoItem] = []
    seen_ids: set[str] = set()
    seen_tokens: set[str] = set()

    def add_videos(batch: list[VideoItem]) -> None:
        for v in batch:
            if v.video_id not in seen_ids:
                seen_ids.add(v.video_id)
                collected.append(v)

    if popular_token:
        # Doğrudan YouTube'un sunucu taraflı "Popular" (Popüler) sıralamasını çek
        current_token: str | None = popular_token
        while current_token and len(collected) < count:
            if current_token in seen_tokens:
                break
            seen_tokens.add(current_token)
            check_cancelled()

            data = _post_browse(
                session=session,
                token=current_token,
                context=context,
                api_key=api_key,
                referer=videos_url,
                timeout=timeout,
            )
            batch, next_token = _extract_from_browse_response(data)
            add_videos(batch)
            report()

            if not next_token or len(collected) >= count:
                break
            current_token = next_token
            time.sleep(0.2)

        return channel_title, collected[:count]

    if already_popular:
        initial_videos, current_token = _extract_initial_tab_videos(tab_data)
        add_videos(initial_videos)
        report()
        while current_token and len(collected) < count:
            if current_token in seen_tokens:
                break
            seen_tokens.add(current_token)
            check_cancelled()

            data = _post_browse(
                session=session,
                token=current_token,
                context=context,
                api_key=api_key,
                referer=videos_url,
                timeout=timeout,
            )
            batch, next_token = _extract_from_browse_response(data)
            add_videos(batch)
            report()
            current_token = next_token
            if current_token and len(collected) < count:
                time.sleep(0.2)
        return channel_title, collected[:count]

    # Yedek yol: Çok az videosu olan kanallarda YouTube "Popular" çipini göstermeyebilir.
    # Bu durumda mevcut videoları çekip izlenme sayısına göre yerel olarak sırala.
    initial_videos, current_token = _extract_initial_tab_videos(tab_data)
    add_videos(initial_videos)
    report()

    pages = 0
    max_fallback_pages = 30
    while current_token and pages < max_fallback_pages:
        if current_token in seen_tokens:
            break
        seen_tokens.add(current_token)
        pages += 1
        check_cancelled()

        data = _post_browse(
            session=session,
            token=current_token,
            context=context,
            api_key=api_key,
            referer=videos_url,
            timeout=timeout,
        )
        batch, next_token = _extract_from_browse_response(data)
        add_videos(batch)
        report()
        current_token = next_token
        if current_token:
            time.sleep(0.2)

    collected.sort(key=lambda v: v.view_count, reverse=True)
    return channel_title, collected[:count]


def get_popular_video_urls(channel_url: str, count: int) -> list[str]:
    """Başka Python script'lerinden kolayca import edilebilen yardımcı fonksiyon."""
    _, videos = fetch_popular_videos(channel_url, count)
    return [v.url for v in videos]


def sanitize_filename(name: str) -> str:
    """Windows ve diğer işletim sistemleri için güvenli dosya adı üretir."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    cleaned = re.sub(r"\s+", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned)
    return cleaned[:80] or "youtube_kanal"


def save_links_to_txt(videos: list[VideoItem], output_path: Path) -> Path:
    """Video linklerini tek satır tek satır .txt dosyasına yazar."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [v.url for v in videos]
    content = "\n".join(lines) + ("\n" if lines else "")
    output_path.write_text(content, encoding="utf-8")
    return output_path.resolve()
