package com.yask.nexus;

import android.Manifest;
import android.app.Activity;
import android.app.DownloadManager;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.os.Message;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.PermissionRequest;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.OutputStream;
import java.util.ArrayList;
import java.util.List;

public class MainActivity extends Activity {

    private static final String HOME_HOST = "nexus-ai-gjbp.onrender.com";
    private static final String HOME_URL = "https://" + HOME_HOST + "/";

    private static final int COLOR_BG = Color.parseColor("#05070d");
    private static final int COLOR_TEXT = Color.parseColor("#e8f1f8");
    private static final int COLOR_DIM = Color.parseColor("#7d8fa3");
    private static final int COLOR_ACCENT = Color.parseColor("#42ff8b");

    private static final int REQ_FILE = 1001;
    private static final int REQ_WEB_PERMISSIONS = 1002;
    private static final int REQ_START_PERMISSIONS = 1003;

    private static final int MAX_RETRIES = 8;
    private static final long RETRY_DELAY_MS = 6000L;

    private static final String DOWNLOAD_HOOK_JS =
        "(function(){if(window.__nexusHook)return;window.__nexusHook=1;" +
        "document.addEventListener('click',function(ev){" +
        "var el=ev.target;" +
        "while(el&&(!el.tagName||el.tagName!=='A')){el=el.parentElement;}" +
        "if(!el||!el.hasAttribute('download'))return;" +
        "var href=el.href||'';" +
        "if(href.indexOf('blob:')!==0&&href.indexOf('data:')!==0)return;" +
        "ev.preventDefault();ev.stopPropagation();" +
        "fetch(href).then(function(r){return r.blob();}).then(function(b){" +
        "var fr=new FileReader();" +
        "fr.onloadend=function(){" +
        "var s=String(fr.result||'');var i=s.indexOf(',');" +
        "if(window.NexusAndroid&&i>0){" +
        "NexusAndroid.saveBase64(el.getAttribute('download')||'nexus.bin'," +
        "b.type||'application/octet-stream',s.slice(i+1));}};" +
        "fr.readAsDataURL(b);}).catch(function(){});},true);})();";

    private FrameLayout root;
    private WebView webView;

    private LinearLayout splash;
    private TextView splashSub;
    private LinearLayout errorView;

    private ValueCallback<Uri[]> filePathCallback;
    private Uri cameraUri;
    private PermissionRequest pendingPermissionRequest;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private Runnable retryRunnable;
    private int retries = 0;
    private boolean firstLoadDone = false;
    private boolean mainFrameError = false;

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        configureWindow();
        buildUi();
        configureWebView();
        setContentView(root);

        webView.loadUrl(HOME_URL);
        askStartupPermissions();
        scheduleSplashHints();
    }

    // ---------------------------------------------------------------- janela

    private void configureWindow() {
        Window window = getWindow();
        window.addFlags(WindowManager.LayoutParams.FLAG_DRAWS_SYSTEM_BAR_BACKGROUNDS);
        window.setStatusBarColor(COLOR_BG);
        window.setNavigationBarColor(COLOR_BG);
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
    }

    // ------------------------------------------------------------------ views

    private void buildUi() {
        root = new FrameLayout(this);
        root.setBackgroundColor(COLOR_BG);

        webView = new WebView(this);
        webView.setBackgroundColor(COLOR_BG);
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);
        root.addView(webView, match());

        splash = buildSplash();
        root.addView(splash, match());

        errorView = buildErrorView();
        errorView.setVisibility(View.GONE);
        root.addView(errorView, match());
    }

    private FrameLayout.LayoutParams match() {
        return new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        );
    }

    private LinearLayout buildSplash() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(COLOR_BG);
        box.setClickable(true);
        box.setFocusable(true);

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.nexus_logo);
        box.addView(logo, new LinearLayout.LayoutParams(dp(112), dp(112)));

        TextView title = new TextView(this);
        title.setText("NEXUS_AI");
        title.setTextColor(COLOR_TEXT);
        title.setTextSize(25);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setLetterSpacing(0.18f);
        LinearLayout.LayoutParams titleParams = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        titleParams.topMargin = dp(18);
        box.addView(title, titleParams);

        splashSub = new TextView(this);
        splashSub.setText("Conectando…");
        splashSub.setTextColor(COLOR_DIM);
        splashSub.setTextSize(13);
        LinearLayout.LayoutParams subParams = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        subParams.topMargin = dp(10);
        box.addView(splashSub, subParams);

        ProgressBar bar = new ProgressBar(this);
        bar.setIndeterminate(true);
        bar.setIndeterminateTintList(ColorStateList.valueOf(COLOR_ACCENT));
        LinearLayout.LayoutParams barParams = new LinearLayout.LayoutParams(dp(30), dp(30));
        barParams.topMargin = dp(26);
        box.addView(bar, barParams);

        return box;
    }

    private LinearLayout buildErrorView() {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(COLOR_BG);
        box.setPadding(dp(32), dp(32), dp(32), dp(32));

        ImageView logo = new ImageView(this);
        logo.setImageResource(R.drawable.nexus_logo);
        logo.setAlpha(0.9f);
        box.addView(logo, new LinearLayout.LayoutParams(dp(84), dp(84)));

        TextView title = new TextView(this);
        title.setText("Sem conexão com o NEXUS");
        title.setTextColor(COLOR_TEXT);
        title.setTextSize(20);
        title.setTypeface(Typeface.DEFAULT_BOLD);
        title.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams titleParams = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        titleParams.topMargin = dp(20);
        box.addView(title, titleParams);

        TextView desc = new TextView(this);
        desc.setText("Verifique sua internet e tente de novo.\nO servidor gratuito pode levar até 1 minuto para acordar.");
        desc.setTextColor(COLOR_DIM);
        desc.setTextSize(14);
        desc.setGravity(Gravity.CENTER);
        desc.setLineSpacing(dp(3), 1f);
        LinearLayout.LayoutParams descParams = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        descParams.topMargin = dp(10);
        box.addView(desc, descParams);

        Button retry = new Button(this);
        retry.setText("Tentar novamente");
        retry.setAllCaps(false);
        retry.setTextSize(15);
        retry.setTextColor(COLOR_BG);
        GradientDrawable bg = new GradientDrawable();
        bg.setColor(COLOR_ACCENT);
        bg.setCornerRadius(dp(16));
        retry.setBackground(bg);
        retry.setPadding(dp(28), dp(12), dp(28), dp(12));
        retry.setMinHeight(0);
        retry.setMinWidth(0);
        LinearLayout.LayoutParams buttonParams = new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT
        );
        buttonParams.topMargin = dp(26);
        box.addView(retry, buttonParams);
        retry.setOnClickListener(v -> {
            retries = 0;
            mainFrameError = false;
            hideError();
            showSplash("Reconectando…");
            webView.loadUrl(HOME_URL);
        });

        return box;
    }

    // ---------------------------------------------------------------- webview

    @SuppressWarnings("deprecation")
    private void configureWebView() {
        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(true);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setSupportMultipleWindows(true);
        settings.setJavaScriptCanOpenWindowsAutomatically(true);
        settings.setLoadWithOverviewMode(true);
        settings.setUseWideViewPort(false);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);
        settings.setUserAgentString(settings.getUserAgentString() + " NexusApp/1.0");

        CookieManager cookies = CookieManager.getInstance();
        cookies.setAcceptCookie(true);
        cookies.setAcceptThirdPartyCookies(webView, true);

        webView.addJavascriptInterface(new NexusBridge(), "NexusAndroid");

        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri == null) {
                    return false;
                }

                String scheme = uri.getScheme();
                if ("http".equals(scheme) || "https".equals(scheme)) {
                    String host = uri.getHost();
                    if (host != null && (host.equals(HOME_HOST) || host.endsWith(".onrender.com"))) {
                        return false;
                    }
                    openExternal(uri);
                    return true;
                }

                if ("blob".equals(scheme) || "data".equals(scheme) || "about".equals(scheme)
                    || "javascript".equals(scheme)) {
                    return false;
                }

                openExternal(uri);
                return true;
            }

            @Override
            public void onPageStarted(WebView view, String url, android.graphics.Bitmap favicon) {
                mainFrameError = false;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (mainFrameError) {
                    return;
                }
                firstLoadDone = true;
                retries = 0;
                hideSplash();
                hideError();
                webView.evaluateJavascript(DOWNLOAD_HOOK_JS, null);
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame()) {
                    onMainFrameFailure();
                }
            }

            @Override
            public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) {
                if (request != null && request.isForMainFrame()
                    && response != null && response.getStatusCode() >= 500) {
                    onMainFrameFailure();
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                return openFileChooser(callback, params);
            }

            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(() -> handleWebPermission(request));
            }

            @Override
            public void onPermissionRequestCanceled(PermissionRequest request) {
                if (pendingPermissionRequest == request) {
                    pendingPermissionRequest = null;
                }
            }

            @Override
            public boolean onCreateWindow(WebView view, boolean isDialog, boolean isUserGesture,
                                          Message resultMsg) {
                // Links com target="_blank" (ex.: openrouter.ai) abrem no navegador.
                final WebView temporary = new WebView(MainActivity.this);
                temporary.setWebViewClient(new WebViewClient() {
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest request) {
                        openExternal(request.getUrl());
                        ui.post(temporary::destroy);
                        return true;
                    }
                });
                WebView.WebViewTransport transport = (WebView.WebViewTransport) resultMsg.obj;
                transport.setWebView(temporary);
                resultMsg.sendToTarget();
                return true;
            }
        });

        webView.setDownloadListener(new DownloadListener() {
            @Override
            public void onDownloadStart(String url, String userAgent, String contentDisposition,
                                        String mimeType, long contentLength) {
                if (url == null) {
                    return;
                }
                if (url.startsWith("blob:") || url.startsWith("data:")) {
                    saveBlobViaJs(url);
                } else if (url.startsWith("http://") || url.startsWith("https://")) {
                    handleHttpDownload(url, userAgent, contentDisposition, mimeType);
                }
            }
        });
    }

    // ---------------------------------------------------------- estado / erros

    private void scheduleSplashHints() {
        ui.postDelayed(() -> {
            if (splash != null && splash.getVisibility() == View.VISIBLE && splashSub != null) {
                splashSub.setText("Acordando o servidor…");
            }
        }, 9000);
    }

    private void onMainFrameFailure() {
        mainFrameError = true;

        if (!firstLoadDone && retries < MAX_RETRIES) {
            retries++;
            showSplash("Acordando o servidor…");
            if (retryRunnable != null) {
                ui.removeCallbacks(retryRunnable);
            }
            retryRunnable = () -> {
                retryRunnable = null;
                webView.loadUrl(HOME_URL);
            };
            ui.postDelayed(retryRunnable, RETRY_DELAY_MS);
            return;
        }

        showError();
    }

    private void showSplash(String message) {
        if (errorView != null) {
            errorView.setVisibility(View.GONE);
        }
        if (splash != null) {
            splash.animate().cancel();
            splash.setAlpha(1f);
            splash.setVisibility(View.VISIBLE);
            if (splashSub != null && message != null) {
                splashSub.setText(message);
            }
        }
    }

    private void hideSplash() {
        if (splash == null || splash.getVisibility() != View.VISIBLE) {
            return;
        }
        splash.animate().alpha(0f).setDuration(220).withEndAction(() -> {
            if (splash != null) {
                splash.setVisibility(View.GONE);
            }
        });
    }

    private void showError() {
        if (splash != null) {
            splash.setVisibility(View.GONE);
        }
        if (errorView != null) {
            errorView.setVisibility(View.VISIBLE);
        }
    }

    private void hideError() {
        if (errorView != null) {
            errorView.setVisibility(View.GONE);
        }
    }

    // -------------------------------------------------------------- navegacao

    private void openExternal(Uri uri) {
        if (uri == null) {
            return;
        }
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, uri);
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(intent);
        } catch (Exception err) {
            toast("Não há app para abrir este link");
        }
    }

    @Override
    public void onBackPressed() {
        if (webView != null && webView.canGoBack()) {
            webView.goBack();
            return;
        }
        super.onBackPressed();
    }

    // -------------------------------------------------------------- anexos

    private boolean openFileChooser(ValueCallback<Uri[]> callback, WebChromeClient.FileChooserParams params) {
        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(null);
        }
        filePathCallback = callback;
        cameraUri = null;

        boolean multiple = params.getMode() == WebChromeClient.FileChooserParams.MODE_OPEN_MULTIPLE;
        String[] accept = params.getAcceptTypes();
        boolean imagesOnly = accept != null && accept.length > 0;
        boolean allowsImages = accept == null || accept.length == 0;

        if (accept != null) {
            for (String raw : accept) {
                if (raw == null) {
                    continue;
                }
                String type = raw.trim().toLowerCase();
                if (type.isEmpty()) {
                    continue;
                }
                boolean isImage = type.startsWith("image/") || type.matches("\\.(png|jpe?g|gif|webp|bmp|heic|heif)");
                if (isImage) {
                    allowsImages = true;
                } else {
                    imagesOnly = false;
                }
            }
        }

        Intent content = new Intent(Intent.ACTION_GET_CONTENT);
        content.addCategory(Intent.CATEGORY_OPENABLE);
        content.setType(imagesOnly ? "image/*" : "*/*");
        if (multiple) {
            content.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
        }

        Intent chooser = Intent.createChooser(content, "Anexar arquivo");

        if (allowsImages && hasPermission(Manifest.permission.CAMERA)) {
            try {
                Intent capture = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                cameraUri = createCameraUri();
                capture.putExtra(MediaStore.EXTRA_OUTPUT, cameraUri);
                capture.setClipData(ClipData.newRawUri("foto", cameraUri));
                capture.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                    | Intent.FLAG_GRANT_READ_URI_PERMISSION);
                grantCameraAccess(capture, cameraUri);
                chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, new Intent[]{capture});
            } catch (Exception err) {
                cameraUri = null;
            }
        }

        try {
            startActivityForResult(chooser, REQ_FILE);
            return true;
        } catch (Exception err) {
            filePathCallback = null;
            cameraUri = null;
            toast("Não foi possível abrir o seletor de arquivos");
            return false;
        }
    }

    private void grantCameraAccess(Intent capture, Uri uri) {
        try {
            List<ResolveInfo> apps = getPackageManager()
                .queryIntentActivities(capture, PackageManager.MATCH_DEFAULT_ONLY);
            for (ResolveInfo info : apps) {
                grantUriPermission(
                    info.activityInfo.packageName,
                    uri,
                    Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION
                );
            }
        } catch (Exception ignored) {
        }
    }

    private Uri createCameraUri() throws Exception {
        File dir = new File(getCacheDir(), "camera");
        if (!dir.exists() && !dir.mkdirs()) {
            throw new Exception("sem pasta de camera");
        }
        File file = new File(dir, "foto-" + System.currentTimeMillis() + ".jpg");
        if (!file.createNewFile()) {
            throw new Exception("sem arquivo de camera");
        }
        return Uri.parse("content://" + NexusFileProvider.AUTHORITY + "/camera/" + file.getName());
    }

    private File cameraFile(Uri uri) {
        if (uri == null) {
            return null;
        }
        String name = uri.getLastPathSegment();
        if (name == null) {
            return null;
        }
        return new File(new File(getCacheDir(), "camera"), name);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode != REQ_FILE) {
            super.onActivityResult(requestCode, resultCode, data);
            return;
        }

        Uri[] result = null;

        if (resultCode == RESULT_OK) {
            ArrayList<Uri> list = new ArrayList<>();

            if (data != null) {
                ClipData clip = data.getClipData();
                if (clip != null) {
                    for (int i = 0; i < clip.getItemCount(); i++) {
                        Uri uri = clip.getItemAt(i).getUri();
                        if (uri != null) {
                            list.add(uri);
                        }
                    }
                } else if (data.getData() != null) {
                    list.add(data.getData());
                }
            }

            if (list.isEmpty() && cameraUri != null) {
                File photo = cameraFile(cameraUri);
                if (photo != null && photo.exists() && photo.length() > 0) {
                    list.add(cameraUri);
                }
            }

            if (!list.isEmpty()) {
                result = list.toArray(new Uri[0]);
            }
        }

        if (cameraUri != null) {
            File photo = cameraFile(cameraUri);
            if (photo != null && photo.length() == 0) {
                photo.delete();
            }
        }
        cameraUri = null;

        if (filePathCallback != null) {
            filePathCallback.onReceiveValue(result);
            filePathCallback = null;
        }
    }

    // ------------------------------------------------------------ permissoes

    private boolean hasPermission(String permission) {
        return checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED;
    }

    private void askStartupPermissions() {
        List<String> needed = new ArrayList<>();
        if (!hasPermission(Manifest.permission.CAMERA)) {
            needed.add(Manifest.permission.CAMERA);
        }
        if (!hasPermission(Manifest.permission.RECORD_AUDIO)) {
            needed.add(Manifest.permission.RECORD_AUDIO);
        }
        if (Build.VERSION.SDK_INT < 29 && !hasPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE)) {
            needed.add(Manifest.permission.WRITE_EXTERNAL_STORAGE);
        }
        if (!needed.isEmpty()) {
            requestPermissions(needed.toArray(new String[0]), REQ_START_PERMISSIONS);
        }
    }

    private void handleWebPermission(PermissionRequest request) {
        List<String> needed = new ArrayList<>();

        for (String resource : request.getResources()) {
            if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)
                && !hasPermission(Manifest.permission.RECORD_AUDIO)) {
                needed.add(Manifest.permission.RECORD_AUDIO);
            }
            if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)
                && !hasPermission(Manifest.permission.CAMERA)) {
                needed.add(Manifest.permission.CAMERA);
            }
        }

        if (needed.isEmpty()) {
            request.grant(request.getResources());
            return;
        }

        if (pendingPermissionRequest != null) {
            pendingPermissionRequest.deny();
        }
        pendingPermissionRequest = request;
        requestPermissions(needed.toArray(new String[0]), REQ_WEB_PERMISSIONS);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);

        if (requestCode != REQ_WEB_PERMISSIONS || pendingPermissionRequest == null) {
            return;
        }

        boolean granted = grantResults.length > 0;
        for (int result : grantResults) {
            if (result != PackageManager.PERMISSION_GRANTED) {
                granted = false;
                break;
            }
        }

        if (granted) {
            pendingPermissionRequest.grant(pendingPermissionRequest.getResources());
        } else {
            pendingPermissionRequest.deny();
        }
        pendingPermissionRequest = null;
    }

    // -------------------------------------------------------------- downloads

    private void handleHttpDownload(String url, String userAgent, String contentDisposition, String mime) {
        try {
            String name = URLUtil.guessFileName(url, contentDisposition, mime);
            if (name == null || name.trim().isEmpty()) {
                name = "nexus-download";
            }

            DownloadManager.Request request = new DownloadManager.Request(Uri.parse(url));
            String cookies = CookieManager.getInstance().getCookie(url);
            if (cookies != null && !cookies.isEmpty()) {
                request.addRequestHeader("Cookie", cookies);
            }
            if (userAgent != null) {
                request.addRequestHeader("User-Agent", userAgent);
            }
            request.setTitle(name);
            request.setDescription("NEXUS AI");
            if (mime != null && !mime.isEmpty()) {
                request.setMimeType(mime);
            }
            request.setNotificationVisibility(
                DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED
            );

            boolean publicDir = Build.VERSION.SDK_INT >= 29
                || hasPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE);
            try {
                if (publicDir) {
                    request.setDestinationInExternalPublicDir(
                        Environment.DIRECTORY_DOWNLOADS, "NEXUS/" + name
                    );
                } else {
                    request.setDestinationInExternalFilesDir(
                        this, Environment.DIRECTORY_DOWNLOADS, name
                    );
                }
            } catch (Exception fallback) {
                request.setDestinationInExternalFilesDir(
                    this, Environment.DIRECTORY_DOWNLOADS, name
                );
            }

            DownloadManager manager = (DownloadManager) getSystemService(DOWNLOAD_SERVICE);
            if (manager != null) {
                manager.enqueue(request);
                toast("Baixando " + name);
            }
        } catch (Exception err) {
            toast("Não foi possível baixar este arquivo");
        }
    }

    private void saveBlobViaJs(String url) {
        String safeUrl = url.replace("\\", "\\\\").replace("'", "\\'");
        String js = "(function(){fetch('" + safeUrl + "').then(function(r){return r.blob();})"
            + ".then(function(b){var fr=new FileReader();fr.onloadend=function(){"
            + "var s=String(fr.result||'');var i=s.indexOf(',');"
            + "if(window.NexusAndroid&&i>0){NexusAndroid.saveBase64('nexus-download',"
            + "b.type||'application/octet-stream',s.slice(i+1));}};fr.readAsDataURL(b);})"
            + ".catch(function(){});})()";
        webView.evaluateJavascript(js, null);
    }

    private String writeDownload(String name, String mime, byte[] bytes) throws Exception {
        String safeName = sanitizeFileName(name);
        String safeMime = (mime == null || mime.trim().isEmpty())
            ? "application/octet-stream" : mime;

        if (Build.VERSION.SDK_INT >= 29) {
            ContentValues values = new ContentValues();
            values.put(MediaStore.MediaColumns.DISPLAY_NAME, safeName);
            values.put(MediaStore.MediaColumns.MIME_TYPE, safeMime);
            values.put(MediaStore.MediaColumns.RELATIVE_PATH,
                Environment.DIRECTORY_DOWNLOADS + "/NEXUS");

            Uri uri = getContentResolver().insert(
                MediaStore.Downloads.EXTERNAL_CONTENT_URI, values
            );
            if (uri == null) {
                throw new Exception("nao foi possivel criar o arquivo");
            }
            try (OutputStream stream = getContentResolver().openOutputStream(uri)) {
                if (stream == null) {
                    throw new Exception("sem stream");
                }
                stream.write(bytes);
            }
            return "Download/NEXUS/" + safeName;
        }

        File dir;
        if (hasPermission(Manifest.permission.WRITE_EXTERNAL_STORAGE)) {
            dir = new File(
                Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS),
                "NEXUS"
            );
        } else {
            File base = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
            if (base == null) {
                base = getFilesDir();
            }
            dir = new File(base, "NEXUS");
        }
        if (!dir.exists() && !dir.mkdirs()) {
            throw new Exception("sem pasta de download");
        }

        File file = new File(dir, safeName);
        if (file.exists()) {
            file = new File(dir, System.currentTimeMillis() + "-" + safeName);
        }
        try (FileOutputStream stream = new FileOutputStream(file)) {
            stream.write(bytes);
        }
        return file.getAbsolutePath();
    }

    private String sanitizeFileName(String name) {
        String safe = name == null ? "" : name.trim();
        safe = safe.replaceAll("[\\\\/:*?\"<>|\\p{Cntrl}]", "_");
        if (safe.isEmpty() || safe.equals(".") || safe.equals("..")) {
            safe = "nexus.bin";
        }
        return safe;
    }

    private void toast(String message) {
        runOnUiThread(() -> Toast.makeText(this, message, Toast.LENGTH_SHORT).show());
    }

    private class NexusBridge {
        @JavascriptInterface
        public void saveBase64(String name, String mime, String base64) {
            try {
                byte[] bytes = Base64.decode(base64, Base64.DEFAULT);
                String saved = writeDownload(name, mime, bytes);
                toast("Arquivo salvo em " + saved);
            } catch (Exception err) {
                toast("Não foi possível salvar o arquivo");
            }
        }
    }

    // ---------------------------------------------------------------- ciclo

    @Override
    protected void onPause() {
        if (webView != null) {
            webView.onPause();
        }
        CookieManager.getInstance().flush();
        super.onPause();
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (webView != null) {
            webView.onResume();
        }
    }

    @Override
    protected void onDestroy() {
        if (ui != null) {
            ui.removeCallbacksAndMessages(null);
        }
        if (webView != null) {
            root.removeView(webView);
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }
}
