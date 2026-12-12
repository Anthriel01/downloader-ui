package app.downloader.mobile;

import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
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
        notifyListeners("shared", e);
    }

    private static String sharedText(Intent intent) {
        if (intent == null || !Intent.ACTION_SEND.equals(intent.getAction())) return null;
        String text = intent.getStringExtra(Intent.EXTRA_TEXT);
        return text == null || text.trim().isEmpty() ? null : text;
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
        if (url == null) { call.reject("url is required"); return; }
        filename = filename.replaceAll("[\\\\/:*?\"<>|]", "_");
        DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
        JSObject headers = call.getObject("headers", new JSObject());
        for (Iterator<String> it = headers.keys(); it.hasNext(); ) {
            String k = it.next();
            req.addRequestHeader(k, headers.optString(k));
        }
        String mime = call.getString("mime");
        if (mime == null) {
            String ext = MimeTypeMap.getFileExtensionFromUrl(filename);
            mime = ext == null ? null : MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext.toLowerCase());
        }
        if (mime != null) req.setMimeType(mime);
        req.setTitle(filename);
        req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
        req.setAllowedOverMetered(true); // the UI already asked for big files on mobile data
        req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "Downloader/" + filename);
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
