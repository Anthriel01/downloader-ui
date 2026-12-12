package app.downloader.mobile;

import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.media.MediaScannerConnection;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.Uri;
import android.os.Environment;
import android.webkit.MimeTypeMap;
import com.getcapacitor.JSArray;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.Iterator;
import org.json.JSONException;

/** Native side of frontend/src/adapters/AppDevice.ts: network cost, system downloads, share sheet, Tailscale. */
@CapacitorPlugin(name = "DownloaderBridge")
public class DownloaderBridgePlugin extends Plugin {

    private String pendingShare;
    private ConnectivityManager.NetworkCallback callback;

    @Override
    public void load() {
        pendingShare = sharedText(getActivity().getIntent());
        ConnectivityManager cm = connectivity();
        callback = new ConnectivityManager.NetworkCallback() {
            @Override public void onCapabilitiesChanged(Network n, NetworkCapabilities c) { notifyListeners("networkChange", new JSObject()); }
            @Override public void onLost(Network n) { notifyListeners("networkChange", new JSObject()); }
        };
        cm.registerDefaultNetworkCallback(callback);
    }

    @Override
    protected void handleOnDestroy() {
        if (callback != null) connectivity().unregisterNetworkCallback(callback);
    }

    @Override
    protected void handleOnNewIntent(Intent intent) {
        String text = sharedText(intent);
        if (text == null) return;
        JSObject e = new JSObject();
        e.put("text", text);
        notifyListeners("shared", e, true); // kept until the page listens (a share can arrive during start-up)
    }

    /** The link in a share: apps put it in EXTRA_TEXT, sometimes only in the subject or the clip data. */
    private static String sharedText(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return null;
        StringBuilder sb = new StringBuilder();
        CharSequence text = intent.getCharSequenceExtra(Intent.EXTRA_TEXT);
        if (text != null) sb.append(text);
        String subject = intent.getStringExtra(Intent.EXTRA_SUBJECT);
        if (subject != null) sb.append('\n').append(subject);
        if (intent.getClipData() != null) {
            for (int i = 0; i < intent.getClipData().getItemCount(); i++) {
                CharSequence t = intent.getClipData().getItemAt(i).getText();
                if (t != null) sb.append('\n').append(t);
            }
        }
        String all = sb.toString();
        intent.setAction(Intent.ACTION_MAIN); // handled: a config change must not deliver it again
        return all.contains("http") ? all.trim() : null;
    }

    private ConnectivityManager connectivity() {
        return (ConnectivityManager) getContext().getSystemService(Context.CONNECTIVITY_SERVICE);
    }

    @PluginMethod
    public void networkCost(PluginCall call) {
        ConnectivityManager cm = connectivity();
        Network active = cm.getActiveNetwork();
        NetworkCapabilities caps = active == null ? null : cm.getNetworkCapabilities(active);
        JSObject r = new JSObject();
        r.put("connected", caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET));
        r.put("metered", cm.isActiveNetworkMetered());
        r.put("vpn", caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN));
        String type = "unknown";
        if (caps != null) {
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)) type = "cellular";
            else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) type = "wifi";
            else if (caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)) type = "ethernet";
        }
        r.put("type", type);
        call.resolve(r);
    }

    @PluginMethod
    public void save(PluginCall call) {
        String url = call.getString("url");
        String filename = call.getString("filename", "download");
        filename = safeName(filename);
        if (url == null) { call.reject("url is required"); return; }
        DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
        JSObject headers = call.getObject("headers", new JSObject());
        for (Iterator<String> it = headers.keys(); it.hasNext(); ) {
            String k = it.next();
            req.addRequestHeader(k, headers.optString(k));
        }
        String mime = call.getString("mime");
        if (mime == null) mime = mimeFromName(filename);
        if (mime != null) req.setMimeType(mime);
        req.setTitle(filename);
        req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
        req.setAllowedOverMetered(true); // the UI already asked for big files on mobile data
        // Videos, photos and music go where the gallery and music apps look; anything else to Downloads.
        req.setDestinationInExternalPublicDir(publicDirFor(mime), "Downloader/" + filename);
        DownloadManager dm = (DownloadManager) getContext().getSystemService(Context.DOWNLOAD_SERVICE);
        JSObject r = new JSObject();
        r.put("id", String.valueOf(dm.enqueue(req)));
        call.resolve(r);
    }

    @PluginMethod
    public void states(PluginCall call) {
        JSArray ids = call.getArray("ids", new JSArray());
        DownloadManager dm = (DownloadManager) getContext().getSystemService(Context.DOWNLOAD_SERVICE);
        JSObject states = new JSObject();
        try {
            for (int i = 0; i < ids.length(); i++) {
                String id = ids.getString(i);
                String state = "failed"; // unknown id: removed by the user
                try (Cursor c = dm.query(new DownloadManager.Query().setFilterById(Long.parseLong(id)))) {
                    if (c != null && c.moveToFirst()) {
                        int s = c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS));
                        if (s == DownloadManager.STATUS_SUCCESSFUL) scan(c);
                        state = s == DownloadManager.STATUS_SUCCESSFUL ? "done"
                            : s == DownloadManager.STATUS_FAILED ? "failed"
                            : s == DownloadManager.STATUS_RUNNING ? "running" : "pending";
                    }
                } catch (NumberFormatException ignored) { }
                states.put(id, state);
            }
        } catch (JSONException e) {
            call.reject("bad ids");
            return;
        }
        JSObject r = new JSObject();
        r.put("states", states);
        call.resolve(r);
    }

    /** The download path is parsed as a URI: '#' or '?' would cut the name (and its extension) off. */
    static String safeName(String name) {
        String clean = name.replaceAll("[#?%:*\"<>|\\\\/]+", " ").replaceAll("\\s+", " ")
                .replaceAll(" ?\\[ ?\\]", "").replaceAll(" (\\.[A-Za-z0-9]+)$", "$1").trim();
        if (clean.startsWith(".")) clean = "file" + clean;
        return clean.isEmpty() ? "download" : clean;
    }

    static String mimeFromName(String filename) {
        int dot = filename.lastIndexOf('.');
        if (dot < 0 || dot == filename.length() - 1) return null;
        return MimeTypeMap.getSingleton().getMimeTypeFromExtension(filename.substring(dot + 1).toLowerCase());
    }

    static String publicDirFor(String mime) {
        if (mime == null) return Environment.DIRECTORY_DOWNLOADS;
        if (mime.startsWith("video/")) return Environment.DIRECTORY_MOVIES;
        if (mime.startsWith("image/")) return Environment.DIRECTORY_PICTURES;
        if (mime.startsWith("audio/")) return Environment.DIRECTORY_MUSIC;
        return Environment.DIRECTORY_DOWNLOADS;
    }

    /** Make sure the gallery lists a finished file right away. */
    private void scan(Cursor c) {
        try {
            String uri = c.getString(c.getColumnIndexOrThrow(DownloadManager.COLUMN_LOCAL_URI));
            String mime = c.getString(c.getColumnIndexOrThrow(DownloadManager.COLUMN_MEDIA_TYPE));
            if (uri == null) return;
            String path = Uri.parse(uri).getPath();
            if (path != null) MediaScannerConnection.scanFile(getContext(), new String[] { path }, new String[] { mime }, null);
        } catch (IllegalArgumentException ignored) { }
    }

    @PluginMethod
    public void takeShared(PluginCall call) {
        JSObject r = new JSObject();
        r.put("text", pendingShare);
        pendingShare = null;
        call.resolve(r);
    }

    @PluginMethod
    public void openTailscale(PluginCall call) {
        Intent intent = getContext().getPackageManager().getLaunchIntentForPackage("com.tailscale.ipn");
        if (intent == null) intent = new Intent(Intent.ACTION_VIEW, Uri.parse("market://details?id=com.tailscale.ipn"));
        intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        getContext().startActivity(intent);
        call.resolve();
    }
}
