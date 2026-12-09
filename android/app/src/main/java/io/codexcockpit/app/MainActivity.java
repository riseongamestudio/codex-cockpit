package io.codexcockpit.app;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.net.http.SslError;
import android.provider.Settings;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.view.inputmethod.InputMethodManager;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.ScrollView;
import android.widget.Toast;
import java.net.URI;

public final class MainActivity extends Activity {
    private static final int BACKGROUND = Color.rgb(17, 17, 17);
    private static final int TEXT = Color.rgb(236, 236, 236);
    private SharedPreferences preferences;
    private FrameLayout root;
    private WebView web;
    private URI origin;
    private View setup;
    private LinearLayout errorBanner;
    private Connections connections;
    private LanDiscovery discovery;
    private EditText setupInput;
    private LinearLayout setupResults;
    private TextView discoveryStatus;
    private boolean resumed, discoveryAttempted;
    private String pendingAddress;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);
        if (Build.VERSION.SDK_INT >= 30) getWindow().setDecorFitsSystemWindows(false);
        preferences = getSharedPreferences("cockpit", MODE_PRIVATE);
        discovery = new LanDiscovery(this);
        connections = new Connections(this,preferences,new Connections.Listener() {
            public void switchTo(String address) {
                if (setup != null) { pendingAddress=address; return; }
                loadAddress(address);
            }
            public void discover() {
                if (!resumed || setup != null) return;
                discovery.start(new LanDiscovery.Listener() {
                    public void found(String name,String address,String id) { connections.discovered(address,id); }
                    public void finished() { }
                });
            }
        });
        root = new FrameLayout(this);
        root.setBackgroundColor(BACKGROUND);
        root.setOnApplyWindowInsetsListener((view, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
                android.graphics.Insets keyboard = insets.getInsets(WindowInsets.Type.ime());
                view.setPadding(bars.left, bars.top, bars.right, Math.max(bars.bottom, keyboard.bottom));
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        setContentView(root);
        if (Build.VERSION.SDK_INT >= 33) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT, this::handleBack);
        }
        String incoming = deepLink(getIntent());
        String saved = preferences.getString("server_url", "");
        if (incoming != null || "io.codexcockpit.app.SETUP".equals(getIntent().getAction())) showSetup(incoming == null ? saved : incoming);
        else if (saved.isEmpty()) showSetup("");
        else {
            try {
                ensureWeb();
                origin = ServerAddress.parse(saved);
                connections.selected(saved,false);
                if (state == null || web.restoreState(state) == null) web.loadUrl(saved);
            } catch (IllegalArgumentException error) { showSetup(saved); }
        }
    }

    @Override protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        String incoming = deepLink(intent);
        if (incoming != null) showSetup(incoming);
        else if ("io.codexcockpit.app.SETUP".equals(intent.getAction())) showSetup(preferences.getString("server_url", ""));
    }

    private String deepLink(Intent intent) {
        Uri data = intent.getData();
        return data != null && "codexcockpit".equals(data.getScheme()) && "connect".equals(data.getHost())
                ? data.getQueryParameter("url") : null;
    }

    private void loadAddress(String address) {
        String hash="";
        try { String fragment=Uri.parse(web==null?"":web.getUrl()).getEncodedFragment();if(fragment!=null)hash="#"+fragment; } catch(Exception ignored) { }
        origin=ServerAddress.parse(address);ensureWeb();web.loadUrl(address+hash);
    }

    private void closeSetup() {
        if(setup!=null)root.removeView(setup);
        setup=null;discovery.stop();
        if(pendingAddress!=null){String address=pendingAddress;pendingAddress=null;loadAddress(address);}
    }

    private void ensureWeb() {
        if (web != null) return;
        web = new WebView(this);
        web.setBackgroundColor(BACKGROUND);
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        WebSettings settings = web.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        // Carry only a sanitized, user-visible device label to the pairing form.
        // The server parses this UA token; no JS/native bridge or device identifier is exposed.
        settings.setUserAgentString(settings.getUserAgentString() + " CodexCockpitAndroid/0.1.3 CodexCockpitDevice/" + deviceNameToken());
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSafeBrowsingEnabled(true);
        settings.setSupportMultipleWindows(false);
        settings.setJavaScriptCanOpenWindowsAutomatically(false);
        settings.setMediaPlaybackRequiresUserGesture(true);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) { request.deny(); }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                if (!request.isForMainFrame()) return false;
                return route(request.getUrl().toString(), request.hasGesture());
            }
            @Override public void onPageStarted(WebView view, String url, android.graphics.Bitmap icon) {
                hideError();
            }
            @Override public void onPageFinished(WebView view,String url) { connections.refresh(); }
            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    showError("Không kết nối được máy chủ. Đang thử các địa chỉ PC đã ghép đôi.");
                    connections.recover(false);
                }
            }
            @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) {
                handler.cancel();
                showError("Chứng chỉ HTTPS không hợp lệ. Kết nối đã được chặn.");
            }
            @Override public boolean onRenderProcessGone(WebView view, android.webkit.RenderProcessGoneDetail detail) {
                root.removeView(view);
                view.destroy();
                web = null;
                showError("Giao diện đã dừng. Chạm Thử lại để mở lại.");
                return true;
            }
        });
        root.addView(web, 0, new FrameLayout.LayoutParams(-1, -1));
    }

    private boolean route(String address, boolean gesture) {
        Uri uri = Uri.parse(address);
        if ("codexcockpit".equals(uri.getScheme()) && "settings".equals(uri.getHost())) {
            if (gesture) showSetup(preferences.getString("server_url", ""));
            return true;
        }
        try {
            URI target = ServerAddress.parse(address);
            if (origin != null && ServerAddress.sameOrigin(origin, target)) return false;
            if (gesture) {
                try { startActivity(new Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)); }
                catch (ActivityNotFoundException ignored) { Toast.makeText(this, "Không có ứng dụng mở liên kết này.", Toast.LENGTH_SHORT).show(); }
            }
        } catch (IllegalArgumentException ignored) { }
        return true;
    }

    private void showSetup(String prefill) {
        discovery.stop();
        discoveryAttempted=false;
        if (setup != null) root.removeView(setup);
        LinearLayout page = new LinearLayout(this);
        ScrollView scroll=new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.setBackgroundColor(BACKGROUND);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setGravity(Gravity.CENTER_VERTICAL);
        page.setPadding(dp(28), dp(24), dp(28), dp(24));
        page.setBackgroundColor(BACKGROUND);
        TextView mark = label("›_", 34, TEXT);
        mark.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        page.addView(mark);
        TextView heading = label("Codex Cockpit", 27, TEXT);
        heading.setTypeface(Typeface.DEFAULT, Typeface.BOLD);
        LinearLayout.LayoutParams headingParams = new LinearLayout.LayoutParams(-1, -2);
        headingParams.topMargin = dp(24);
        page.addView(heading, headingParams);
        TextView description = label("Kết nối với Cockpit đang chạy trên PC. Khi ở xa, bật Tailscale trên cả hai thiết bị.", 15, Color.rgb(160,160,160));
        description.setLineSpacing(dp(3), 1);
        LinearLayout.LayoutParams descriptionParams = new LinearLayout.LayoutParams(-1, -2);
        descriptionParams.topMargin = dp(12);
        descriptionParams.bottomMargin = dp(24);
        page.addView(description, descriptionParams);
        discoveryStatus=label("Đang tìm PC trong cùng mạng…",13,Color.rgb(160,160,160));
        page.addView(discoveryStatus);
        setupResults=new LinearLayout(this);
        setupResults.setOrientation(LinearLayout.VERTICAL);
        page.addView(setupResults,new LinearLayout.LayoutParams(-1,-2));
        Button scan=new Button(this);
        scan.setText("Tìm lại PC"); scan.setAllCaps(false); scan.setTextColor(TEXT); scan.setBackgroundColor(Color.TRANSPARENT);
        scan.setOnClickListener(view -> startSetupDiscovery());
        page.addView(scan);
        EditText input = new EditText(this);
        setupInput=input;
        input.setSingleLine(true);
        input.setTextColor(TEXT);
        input.setHintTextColor(Color.rgb(120,120,120));
        input.setTextSize(15);
        input.setHint("https://ten-may.tailnet.ts.net");
        input.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI);
        input.setPadding(dp(15), dp(14), dp(15), dp(14));
        input.setBackground(rounded(Color.rgb(35,35,35), Color.rgb(65,65,65), 12));
        input.setText(prefill);
        page.addView(input, new LinearLayout.LayoutParams(-1,-2));
        TextView validation = label("", 13, Color.rgb(245,150,150));
        validation.setPadding(0, dp(8), 0, dp(8));
        page.addView(validation);
        Button connect = new Button(this);
        connect.setText("Kết nối");
        connect.setTextColor(Color.rgb(20,20,20));
        connect.setAllCaps(false);
        connect.setTextSize(15);
        connect.setBackground(rounded(Color.rgb(235,235,235), Color.TRANSPARENT, 24));
        page.addView(connect, new LinearLayout.LayoutParams(-1, dp(48)));
        connect.setOnClickListener(view -> {
            try {
                URI address = ServerAddress.parse(input.getText().toString());
                pendingAddress=null;
                origin = address;
                connections.selected(address.toASCIIString(),true);
                preferences.edit().putString("server_url", ServerAddress.remembered(address)).apply();
                ((InputMethodManager)getSystemService(INPUT_METHOD_SERVICE)).hideSoftInputFromWindow(input.getWindowToken(), 0);
                root.removeView(scroll);
                setup = null;
                discovery.stop();
                ensureWeb();
                web.loadUrl(address.toASCIIString());
            } catch (IllegalArgumentException error) { validation.setText(error.getMessage()); }
        });
        if (web != null) {
            Button cancel = new Button(this);
            cancel.setText("Quay lại");
            cancel.setAllCaps(false);
            cancel.setTextColor(TEXT);
            cancel.setBackgroundColor(Color.TRANSPARENT);
            cancel.setOnClickListener(view -> closeSetup());
            page.addView(cancel);
        }
        scroll.addView(page,new ScrollView.LayoutParams(-1,-2));
        setup = scroll;
        root.addView(scroll, new FrameLayout.LayoutParams(-1, -1));
        if(resumed) startSetupDiscovery();
    }

    private void startSetupDiscovery() {
        if(!resumed || setup == null) return;
        discoveryAttempted=true;
        LinearLayout results=setupResults; EditText input=setupInput; TextView status=discoveryStatus;
        results.removeAllViews(); status.setText("Đang tìm PC trong cùng mạng…");
        java.util.Set<String> found=new java.util.HashSet<>();
        discovery.start(new LanDiscovery.Listener() {
            public void found(String name,String address,String id) {
                if(setup == null || setupResults != results || !found.add(address) || found.size()>3) return;
                Button option=new Button(MainActivity.this);
                option.setText(name+"\n"+address); option.setAllCaps(false); option.setTextColor(TEXT); option.setTextSize(13);
                option.setBackground(rounded(Color.rgb(35,35,35),Color.rgb(65,65,65),10));
                LinearLayout.LayoutParams params=new LinearLayout.LayoutParams(-1,-2); params.topMargin=dp(6); params.bottomMargin=dp(6);
                option.setOnClickListener(view -> input.setText(address)); results.addView(option,params);
                status.setText("Chọn PC để kết nối; xác nhận ghép đôi trên PC một lần.");
                if(found.size()==1 && input.getText().toString().trim().isEmpty()) input.setText(address);
            }
            public void finished() {
                if(setup != null && setupResults==results) status.setText(found.isEmpty()
                        ? "Không thấy PC. Có thể nhập địa chỉ hoặc thử lại khi cùng Wi-Fi."
                        : "Chọn PC để kết nối; xác nhận ghép đôi trên PC một lần.");
            }
        });
    }

    private void showError(String message) {
        hideError();
        errorBanner = new LinearLayout(this);
        errorBanner.setOrientation(LinearLayout.VERTICAL);
        errorBanner.setPadding(dp(20),dp(16),dp(20),dp(16));
        errorBanner.setBackground(rounded(Color.rgb(36,36,36),Color.rgb(65,65,65),16));
        errorBanner.addView(label(message, 14, TEXT));
        LinearLayout actions = new LinearLayout(this);
        Button retry = new Button(this); retry.setText("Thử lại"); retry.setAllCaps(false);
        retry.setOnClickListener(view -> { hideError(); ensureWeb(); web.loadUrl(preferences.getString("server_url", "")); });
        Button server = new Button(this); server.setText("Máy chủ"); server.setAllCaps(false);
        server.setOnClickListener(view -> showSetup(preferences.getString("server_url", "")));
        actions.addView(retry); actions.addView(server); errorBanner.addView(actions);
        FrameLayout.LayoutParams params = new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM);
        params.setMargins(dp(16),dp(16),dp(16),dp(16)); root.addView(errorBanner,params);
    }

    private void hideError() { if(errorBanner != null) { root.removeView(errorBanner); errorBanner = null; } }
    private TextView label(String text, int sp, int color) {
        TextView label = new TextView(this); label.setText(text); label.setTextSize(sp); label.setTextColor(color); return label;
    }
    private GradientDrawable rounded(int fill, int stroke, int radius) {
        GradientDrawable drawable = new GradientDrawable(); drawable.setColor(fill); drawable.setCornerRadius(dp(radius)); drawable.setStroke(dp(1),stroke); return drawable;
    }
    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }

    private String deviceNameToken() {
        String name = null;
        try { name = Settings.Global.getString(getContentResolver(), "device_name"); } catch (RuntimeException ignored) { }
        if (name == null || name.trim().isEmpty()) name = Build.MANUFACTURER + " " + Build.MODEL;
        name = name.replaceAll("\\s+", " ").trim();
        if (name.isEmpty()) name = "Android device";
        if (name.length() > 40) name = name.substring(0, 40).trim();
        return android.util.Base64.encodeToString(name.getBytes(java.nio.charset.StandardCharsets.UTF_8),
                android.util.Base64.URL_SAFE | android.util.Base64.NO_WRAP | android.util.Base64.NO_PADDING);
    }
    @Override public void onBackPressed() { handleBack(); }
    private void handleBack() {
        if (setup != null && web != null) { closeSetup(); }
        else if (web != null) {
            web.evaluateJavascript("(()=>{const d=document.querySelector('.shell-settings-dialog[open]');if(d){d.close();return true;}const s=document.querySelector('.app-shell.sidebar-open');const b=document.getElementById('sidebar-close');if(s&&b){b.click();return true;}return false;})()", handled -> {
                if (!"true".equals(handled)) {
                    if (web != null && web.canGoBack()) web.goBack(); else finish();
                }
            });
        } else finish();
    }
    @Override protected void onSaveInstanceState(Bundle state) { if(web != null) web.saveState(state); super.onSaveInstanceState(state); }
    @Override protected void onPause() { resumed=false; discovery.stop(); connections.stop(); if(web != null) { web.onPause(); web.pauseTimers(); } CookieManager.getInstance().flush(); super.onPause(); }
    @Override protected void onResume() { super.onResume(); resumed=true; connections.start(); if(web != null) { web.resumeTimers(); web.onResume(); } if(setup!=null&&!discoveryAttempted) startSetupDiscovery(); }
    @Override protected void onDestroy() {
        discovery.stop(); connections.destroy();
        if(web != null) { root.removeView(web); web.destroy(); web = null; }
        super.onDestroy();
    }
}
