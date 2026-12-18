package app.maatik.android;

import android.app.Activity;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Intent;
import android.graphics.Insets;
import android.graphics.Bitmap;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;

import java.util.ArrayList;
import java.util.List;

/**
 * Maatik for Android: the maatik website in its own window, with the phone's camera
 * for photographing manuscript pages. The site does the work (login, cropping,
 * upload, proofreading); the app adds the camera and keeps the login.
 */
public class MainActivity extends Activity {
    static final String SITE = "https://pdara--maatik-web.us-east.modal.run/";
    static final String HOST = "pdara--maatik-web.us-east.modal.run";
    static final String OFFLINE = "file:///android_asset/offline.html";
    static final int REQ_FILES = 1;
    /** Quiet retries after a failed page load (a short network drop, or the site restarting after a deploy). */
    static final long[] RETRY_DELAYS_MS = {2000, 5000, 10000};
    /**
     * After the quick retries, keep trying this often while the no-connection page is on screen
     * (the phone's DNS sometimes fails to find the site's name for a minute while Chrome gets through).
     */
    static final long SLOW_RETRY_MS = 30000;

    private WebView web;
    private final Handler ui = new Handler(Looper.getMainLooper());
    /** The site address the app is trying to show; a retry goes back to it, not to the home page. */
    private String wanted = SITE;
    /** The address whose load just failed (its onPageFinished is not a success). */
    private String failedUrl;
    private int failures = 0;
    /** Failed loads in a row (shown on the no-connection page), until the site answers again. */
    private int attempts = 0;
    /** True while the "no connection" page is shown instead of the site. */
    private boolean offline = false;
    /** True while the app is on screen; the slow retries run only then. */
    private boolean visible = false;
    private ConnectivityManager.NetworkCallback netCallback;
    private final Runnable retryNow = this::retry;
    private ValueCallback<Uri[]> pendingFiles;
    private Uri cameraUri;
    /** Files shared to the app, waiting for the site's "upload what was shared" button. */
    private final ArrayList<Uri> shared = new ArrayList<>();

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFFF4EFE6); // --paper
        web = new WebView(this);
        root.addView(web);
        setContentView(root);

        // Android 15 draws apps edge to edge: keep the page clear of the status and navigation bars.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            root.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return WindowInsets.CONSUMED;
            });
        }

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(true);
        s.setUserAgentString(s.getUserAgentString() + " MaatikAndroid/" + appVersion());
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);

        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri u = request.getUrl();
                if (HOST.equals(u.getHost()) || u.toString().startsWith("file:///android_asset/")) {
                    return false; // the site (and the offline page) stay in the app
                }
                // Anything else opens in the phone's browser.
                try {
                    startActivity(new Intent(Intent.ACTION_VIEW, u));
                } catch (Exception ignored) {
                }
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, Bitmap favicon) {
                if (isSite(url)) {
                    wanted = url;
                    if (url.equals(failedUrl)) {
                        failedUrl = null; // a new try of the address that failed
                    }
                }
            }

            @Override
            public void doUpdateVisitedHistory(WebView view, String url, boolean isReload) {
                // Also the site's own page changes (it moves between pages without a full load).
                if (isSite(url) && !url.equals(failedUrl)) {
                    wanted = url;
                }
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (!request.isForMainFrame()) {
                    return;
                }
                String url = request.getUrl().toString();
                failedUrl = url;
                if (isSite(url)) {
                    wanted = url;
                }
                showOffline(error.getErrorCode(), String.valueOf(error.getDescription()));
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (isSite(url) && !url.equals(failedUrl)) {
                    // The site answered: back to normal.
                    failures = 0;
                    attempts = 0;
                    ui.removeCallbacks(retryNow);
                    if (offline) {
                        offline = false;
                        view.clearHistory(); // "back" should not lead to the no-connection page
                    }
                }
                CookieManager.getInstance().flush(); // keep the login after the app is closed
            }
        });

        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (pendingFiles != null) {
                    pendingFiles.onReceiveValue(null);
                    pendingFiles = null;
                }
                // The site's "upload ready files" input (it accepts PDF) gets the shared files directly.
                if (!shared.isEmpty() && !params.isCaptureEnabled() && acceptsPdf(params)) {
                    callback.onReceiveValue(shared.toArray(new Uri[0]));
                    shared.clear();
                    return true;
                }
                pendingFiles = callback;
                try {
                    startActivityForResult(fileIntent(params), REQ_FILES);
                } catch (Exception e) {
                    pendingFiles = null;
                    return false;
                }
                return true;
            }
        });

        if (takeShared(getIntent())) {
            loadSite(SITE + "share?n=" + shared.size());
        } else if (saved != null && web.restoreState(saved) != null && isSite(web.getUrl())) {
            String w = saved.getString("wanted");
            wanted = isSite(w) ? w : web.getUrl();
        } else {
            // A fresh start, or the saved state was the no-connection page: open the site again.
            String w = saved != null ? saved.getString("wanted") : null;
            loadSite(isSite(w) ? w : SITE);
        }
    }

    private static boolean isSite(String url) {
        if (url == null) {
            return false;
        }
        Uri u = Uri.parse(url);
        return "https".equals(u.getScheme()) && HOST.equals(u.getHost());
    }

    private void loadSite(String url) {
        wanted = url;
        web.loadUrl(url);
    }

    /** Goes back to the address that failed (or the home page). */
    private void retry() {
        ui.removeCallbacks(retryNow);
        web.loadUrl(isSite(wanted) ? wanted : SITE);
    }

    /**
     * The site could not be reached. A few quiet retries first (a deploy restarts the site, a phone
     * drops off the network for a moment); after that the page says so, with the error, and the app
     * tries again by itself when the phone is back online or the app is opened again.
     */
    private void showOffline(int code, String description) {
        offline = true;
        attempts++;
        ui.removeCallbacks(retryNow);
        // When the next try comes, so the page can say so (and count down) instead of a silent wait.
        long wait = 0;
        boolean quick = failures < RETRY_DELAYS_MS.length;
        if (quick) {
            wait = RETRY_DELAYS_MS[failures];
            failures++;
        } else if (visible) {
            // The page says the app keeps trying by itself; it does, every half minute, while on screen.
            wait = SLOW_RETRY_MS;
        }
        if (wait > 0) {
            ui.postDelayed(retryNow, wait);
        }
        // The details go after "#" (not "?"), so the asset file is found whatever WebView does with a query.
        Uri.Builder page = new Uri.Builder();
        Uri w = Uri.parse(isSite(wanted) ? wanted : SITE);
        String path = w.getEncodedPath() == null ? "/" : w.getEncodedPath();
        if (w.getEncodedQuery() != null) {
            path += "?" + w.getEncodedQuery();
        }
        page.appendQueryParameter("next", path);
        page.appendQueryParameter("code", String.valueOf(code));
        page.appendQueryParameter("desc", description == null ? "" : description);
        page.appendQueryParameter("tries", String.valueOf(attempts));
        if (quick) {
            page.appendQueryParameter("retrying", String.valueOf(failures));
            page.appendQueryParameter("of", String.valueOf(RETRY_DELAYS_MS.length));
        }
        page.appendQueryParameter("wait", String.valueOf((wait + 999) / 1000));
        web.loadUrl(OFFLINE + "#" + page.build().getEncodedQuery());
    }

    private String appVersion() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "?";
        }
    }

    @Override
    protected void onStart() {
        super.onStart();
        visible = true;
        web.resumeTimers();
        // Back online while the no-connection page is shown: try the site again by itself.
        // (Also called right away when a network is already up, e.g. the app is opened again.)
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        if (cm != null && netCallback == null) {
            netCallback = new ConnectivityManager.NetworkCallback() {
                @Override
                public void onAvailable(Network network) {
                    ui.post(() -> {
                        if (offline) {
                            failures = 0;
                            retry();
                        }
                    });
                }
            };
            try {
                cm.registerDefaultNetworkCallback(netCallback);
            } catch (Exception e) {
                netCallback = null;
            }
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        visible = false;
        // While the app is away the site's own timers (polls, page refreshes) stay quiet. Android
        // often cuts an app's network in the background, and a refresh that failed there came
        // back as the site's error screen. Back on screen they run again.
        web.pauseTimers();
        // No retries in the background; back on screen, the network callback below tries again at once.
        if (offline) {
            ui.removeCallbacks(retryNow);
        }
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        if (cm != null && netCallback != null) {
            try {
                cm.unregisterNetworkCallback(netCallback);
            } catch (Exception ignored) {
            }
        }
        netCallback = null;
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (takeShared(intent)) {
            loadSite(SITE + "share?n=" + shared.size());
        }
    }

    /** Keeps the files of a "share" intent (one or many images, or a PDF). True if there were any. */
    private boolean takeShared(Intent intent) {
        if (intent == null) {
            return false;
        }
        String action = intent.getAction();
        if (!Intent.ACTION_SEND.equals(action) && !Intent.ACTION_SEND_MULTIPLE.equals(action)) {
            return false;
        }
        ArrayList<Uri> got = new ArrayList<>();
        ClipData clip = intent.getClipData();
        if (clip != null) {
            for (int i = 0; i < clip.getItemCount(); i++) {
                if (clip.getItemAt(i).getUri() != null) {
                    got.add(clip.getItemAt(i).getUri());
                }
            }
        }
        if (got.isEmpty()) {
            if (Intent.ACTION_SEND.equals(action)) {
                Uri one = intent.getParcelableExtra(Intent.EXTRA_STREAM);
                if (one != null) {
                    got.add(one);
                }
            } else {
                ArrayList<Uri> many = intent.getParcelableArrayListExtra(Intent.EXTRA_STREAM);
                if (many != null) {
                    got.addAll(many);
                }
            }
        }
        intent.setAction(Intent.ACTION_MAIN); // handled once, also after the activity is recreated
        if (got.isEmpty()) {
            return false;
        }
        shared.clear();
        shared.addAll(got);
        return true;
    }

    private static boolean acceptsPdf(WebChromeClient.FileChooserParams params) {
        for (String t : params.getAcceptTypes()) {
            if (t != null && t.contains("application/pdf")) {
                return true;
            }
        }
        return false;
    }

    /** "Take a photo" on the site opens the camera; "choose photos" offers the gallery and the camera. */
    private Intent fileIntent(WebChromeClient.FileChooserParams params) {
        Intent camera = cameraIntent();
        if (params.isCaptureEnabled() && camera != null) {
            return camera;
        }
        Intent pick = new Intent(Intent.ACTION_GET_CONTENT);
        pick.addCategory(Intent.CATEGORY_OPENABLE);
        pick.setType("image/*");
        if (acceptsPdf(params)) {
            pick.setType("*/*");
            pick.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/*", "application/pdf"});
        }
        pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
                params.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE);
        Intent chooser = Intent.createChooser(pick, getString(R.string.choose_image));
        if (camera != null) {
            chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[]{camera});
        }
        return chooser;
    }

    /** The system camera, writing the full-size photo into Pictures/Maatik (also a backup in the gallery). */
    private Intent cameraIntent() {
        Intent take = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
        if (take.resolveActivity(getPackageManager()) == null) {
            return null;
        }
        ContentValues v = new ContentValues();
        v.put(MediaStore.Images.Media.DISPLAY_NAME, "maatik_" + System.currentTimeMillis() + ".jpg");
        v.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
        v.put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/Maatik");
        cameraUri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, v);
        if (cameraUri == null) {
            return null;
        }
        take.putExtra(MediaStore.EXTRA_OUTPUT, cameraUri);
        take.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
        return take;
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_FILES || pendingFiles == null) {
            return;
        }
        List<Uri> picked = new ArrayList<>();
        if (resultCode == RESULT_OK) {
            ClipData clip = data != null ? data.getClipData() : null;
            if (clip != null) {
                for (int i = 0; i < clip.getItemCount(); i++) {
                    picked.add(clip.getItemAt(i).getUri());
                }
            } else if (data != null && data.getData() != null) {
                picked.add(data.getData());
            } else if (cameraUri != null) {
                picked.add(cameraUri); // the camera wrote the photo where we asked
            }
        }
        if (cameraUri != null && !picked.contains(cameraUri)) {
            // The camera was offered but not used: remove its empty gallery entry.
            try {
                getContentResolver().delete(cameraUri, null, null);
            } catch (Exception ignored) {
            }
        }
        cameraUri = null;
        pendingFiles.onReceiveValue(picked.isEmpty() ? null : picked.toArray(new Uri[0]));
        pendingFiles = null;
    }

    @Override
    protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
        out.putString("wanted", wanted);
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        web.onPause(); // the page sees itself hidden (and the editor saves what is waiting)
        CookieManager.getInstance().flush();
    }

    @Override
    protected void onResume() {
        super.onResume();
        web.onResume();
    }

    @Override
    protected void onDestroy() {
        ui.removeCallbacks(retryNow);
        super.onDestroy();
    }
}
