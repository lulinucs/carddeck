package com.carddeck.pocket;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.ConnectivityManager;
import android.net.Uri;
import android.os.BatteryManager;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.carddeck.display.ServerDiscovery;

import org.json.JSONObject;

import java.util.HashMap;
import java.util.Map;

/**
 * Conventional Android smartphone activity for CardDeck Pocket (API 21+ to API 37+).
 *
 * Non-intrusive guarantees:
 * - Standard Android app (no HOME launcher, no boot receiver, no kiosk lock, no global settings).
 * - Optional window-only brightness, optional immersive mode, optional keep-screen-on,
 *   and flexible portrait/landscape orientation.
 * - Suspends polling, watchdog, and Pocket Remote TCP cleanly in onPause/onStop.
 */
public class PocketActivity extends Activity {
    private static final String TAG = "CardDeckPocket";
    private static final String POCKET_PREFS = "carddeck_pocket_prefs";
    private static final String KEY_DEVICE_ID = "pocket_device_id";
    private static final String KEY_IMMERSIVE = "pocket_immersive";
    private static final String KEY_KEEP_SCREEN = "pocket_keep_screen";
    private static final String KEY_ORIENTATION = "pocket_orientation";
    private static final String KEY_WIN_BRIGHTNESS = "pocket_win_brightness";

    private static final int BG_DARK = Color.parseColor("#0D1117");
    private static final int TEXT_PRIMARY = Color.parseColor("#E6EDF3");
    private static final int TEXT_ACCENT = Color.parseColor("#F59E0B");
    private static final int TEXT_MUTED = Color.parseColor("#8B949E");

    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final Object watchdogLock = new Object();

    private FrameLayout rootLayout;
    private WebView webView;
    private LinearLayout statusOverlay;
    private TextView statusTitle;
    private TextView statusDetail;
    private TextView statusMeta;
    private PocketRemoteClient remoteClient;

    private volatile boolean running = false;
    private volatile boolean pageLoaded = false;
    private volatile boolean pageError = false;
    private volatile String currentUrl = null;
    private volatile String allowedHost = null;
    private volatile int remotePort = 0;
    private volatile boolean remoteDesired = false;
    private Thread watchdogThread = null;

    // Insets tracked for Android 15+/17 edge-to-edge compatibility
    private int insetLeft = 0;
    private int insetTop = 0;
    private int insetRight = 0;
    private int insetBottom = 0;

    // Optional window preferences (never modifies Android global settings)
    private volatile boolean immersiveMode = false;
    private volatile boolean keepScreenOn = true;
    private volatile String orientationMode = "auto";
    private volatile int windowBrightnessPct = -1; // -1 = system default

    // Local battery info (read-only sticky broadcast, zero extra permissions)
    private volatile int batteryLevel = -1;
    private volatile boolean batteryCharging = false;
    private volatile String powerSource = "BAT";
    private volatile int batteryMv = 0;
    private volatile int batteryTempTenths = 0;

    private final BroadcastReceiver batteryReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            updateBatteryFromIntent(intent);
        }
    };

    private final BroadcastReceiver netReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            wakeWatchdog();
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        requestWindowFeature(Window.FEATURE_NO_TITLE);

        if (Build.VERSION.SDK_INT >= 21) {
            getWindow().setStatusBarColor(BG_DARK);
            getWindow().setNavigationBarColor(BG_DARK);
        }

        loadLocalPrefs();
        buildUi();
        applyOrientationPref();
        applyKeepScreenOnPref();
        applyWindowBrightnessPref();
        applyImmersivePref();

        updateBatteryFromIntent(registerReceiverCompat(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED)));
        handleIntentExtras(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntentExtras(intent);
    }

    private void handleIntentExtras(Intent intent) {
        if (intent == null) return;
        String token = intent.getStringExtra("auth_token");
        String deviceId = intent.getStringExtra("device_id");
        boolean changed = false;
        if (token != null && token.trim().length() >= 16) {
            ServerDiscovery.saveToken(this, token.trim());
            changed = true;
        }
        if (deviceId != null && deviceId.trim().length() > 0) {
            getPocketPrefs().edit().putString(KEY_DEVICE_ID, deviceId.trim()).apply();
            changed = true;
        }
        String hint = intent.getStringExtra("server_url");
        if (hint != null && hint.startsWith("http://")) {
            Uri u = Uri.parse(hint);
            if (ServerDiscovery.isPrivateLanIp(u.getHost())) {
                ServerDiscovery.saveUrl(this, hint.replaceAll("/+$", ""), u.getHost());
                changed = true;
            }
        }
        if (changed && currentUrl != null) {
            loadServerUrl(currentUrl);
        }
    }

    private SharedPreferences getPocketPrefs() {
        return getSharedPreferences(POCKET_PREFS, Context.MODE_PRIVATE);
    }

    private void loadLocalPrefs() {
        SharedPreferences p = getPocketPrefs();
        immersiveMode = p.getBoolean(KEY_IMMERSIVE, false);
        keepScreenOn = p.getBoolean(KEY_KEEP_SCREEN, true);
        orientationMode = p.getString(KEY_ORIENTATION, "auto");
        windowBrightnessPct = p.getInt(KEY_WIN_BRIGHTNESS, -1);
    }

    private void buildUi() {
        rootLayout = new FrameLayout(this);
        rootLayout.setBackgroundColor(BG_DARK);

        if (Build.VERSION.SDK_INT >= 20) {
            rootLayout.setOnApplyWindowInsetsListener(new View.OnApplyWindowInsetsListener() {
                @Override
                public WindowInsets onApplyWindowInsets(View v, WindowInsets insets) {
                    insetLeft = insets.getSystemWindowInsetLeft();
                    insetTop = insets.getSystemWindowInsetTop();
                    insetRight = insets.getSystemWindowInsetRight();
                    insetBottom = insets.getSystemWindowInsetBottom();
                    applyInsetsPadding();
                    return insets;
                }
            });
        }

        webView = new WebView(this);
        webView.setBackgroundColor(BG_DARK);
        webView.setOverScrollMode(View.OVER_SCROLL_NEVER);

        try {
            CookieManager cm = CookieManager.getInstance();
            cm.setAcceptCookie(true);
            if (Build.VERSION.SDK_INT >= 21) {
                cm.setAcceptThirdPartyCookies(webView, false);
            }
        } catch (Exception ignored) {}

        remoteClient = new PocketRemoteClient(new PocketRemoteClient.StateListener() {
            @Override
            public void onRemoteStateChanged(final String newState, final String detail) {
                uiHandler.post(new Runnable() {
                    @Override
                    public void run() {
                        if (webView != null && pageLoaded) {
                            String js = "window.__pocketRemoteState && window.__pocketRemoteState("
                                    + JSONObject.quote(newState) + "," + JSONObject.quote(detail) + ");";
                            webView.evaluateJavascript(js, null);
                        }
                    }
                });
            }
        });

        webView.addJavascriptInterface(new PocketJsBridge(), "CardDeckPocket");

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(false);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setDisplayZoomControls(false);
        settings.setUseWideViewPort(true);
        settings.setLoadWithOverviewMode(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        if (Build.VERSION.SDK_INT >= 16) {
            settings.setAllowFileAccessFromFileURLs(false);
            settings.setAllowUniversalAccessFromFileURLs(false);
        }

        webView.setWebChromeClient(new WebChromeClient());
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, String url) {
                if (url == null) return true;
                try {
                    Uri parsed = Uri.parse(url);
                    String scheme = parsed.getScheme();
                    String host = parsed.getHost();
                    if ("http".equals(scheme) && host != null && host.equals(allowedHost)
                            && ServerDiscovery.isPrivateLanIp(host)) {
                        return false;
                    }
                } catch (Exception ignored) {}
                Log.w(TAG, "Blocked external navigation: " + url);
                return true;
            }

            @Override
            public void onPageFinished(WebView view, String url) {
                if (!pageError && url != null && allowedHost != null && url.contains(allowedHost)) {
                    pageLoaded = true;
                    showOverlay(false, null, null, null);
                }
            }

            @Override
            public void onReceivedError(WebView view, int errorCode, String description, String failingUrl) {
                if (failingUrl != null && !failingUrl.contains("/pocket")) {
                    return;
                }
                Log.w(TAG, "WebView error (" + errorCode + "): " + description);
                pageError = true;
                pageLoaded = false;
                remoteClient.disconnect();
                showOverlay(true,
                        "CardDeck Companion offline",
                        "Procurando na rede Wi-Fi local (UDP 47322)...",
                        "Dispositivo: " + Build.MODEL + " (" + ServerDiscovery.getLocalWifiIp(PocketActivity.this) + ")");
                wakeWatchdog();
            }
        });

        rootLayout.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));

        // Clean native discovery overlay
        statusOverlay = new LinearLayout(this);
        statusOverlay.setOrientation(LinearLayout.VERTICAL);
        statusOverlay.setGravity(Gravity.CENTER);
        statusOverlay.setBackgroundColor(BG_DARK);
        statusOverlay.setPadding(64, 48, 64, 48);

        TextView brand = new TextView(this);
        brand.setText("CARDDECK POCKET");
        brand.setTextColor(TEXT_ACCENT);
        brand.setTypeface(Typeface.SANS_SERIF, Typeface.BOLD);
        brand.setTextSize(TypedValue.COMPLEX_UNIT_SP, 22);
        brand.setGravity(Gravity.CENTER);
        statusOverlay.addView(brand);

        statusTitle = new TextView(this);
        statusTitle.setText("Procurando CardDeck Companion...");
        statusTitle.setTextColor(TEXT_PRIMARY);
        statusTitle.setTypeface(Typeface.SANS_SERIF, Typeface.BOLD);
        statusTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
        statusTitle.setGravity(Gravity.CENTER);
        statusTitle.setPadding(0, 24, 0, 10);
        statusOverlay.addView(statusTitle);

        statusDetail = new TextView(this);
        statusDetail.setText("Descoberta automática LAN (UDP 47322)");
        statusDetail.setTextColor(TEXT_MUTED);
        statusDetail.setTypeface(Typeface.SANS_SERIF);
        statusDetail.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        statusDetail.setGravity(Gravity.CENTER);
        statusOverlay.addView(statusDetail);

        statusMeta = new TextView(this);
        statusMeta.setText(Build.MODEL + "  •  " + ServerDiscovery.getLocalWifiIp(this));
        statusMeta.setTextColor(TEXT_MUTED);
        statusMeta.setTypeface(Typeface.MONOSPACE);
        statusMeta.setTextSize(TypedValue.COMPLEX_UNIT_SP, 12);
        statusMeta.setGravity(Gravity.CENTER);
        statusMeta.setPadding(0, 24, 0, 0);
        statusOverlay.addView(statusMeta);

        rootLayout.addView(statusOverlay, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));

        setContentView(rootLayout);
    }

    private void applyInsetsPadding() {
        if (rootLayout == null) return;
        if (immersiveMode) {
            rootLayout.setPadding(0, 0, 0, 0);
        } else {
            rootLayout.setPadding(insetLeft, insetTop, insetRight, insetBottom);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        running = true;
        applyImmersivePref();
        applyKeepScreenOnPref();
        applyWindowBrightnessPref();
        try {
            registerReceiverCompat(netReceiver, new IntentFilter(ConnectivityManager.CONNECTIVITY_ACTION));
            Intent bat = registerReceiverCompat(batteryReceiver, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            updateBatteryFromIntent(bat);
        } catch (Exception ignored) {}
        if (webView != null) {
            webView.onResume();
            if (pageLoaded) {
                webView.evaluateJavascript("window.__pocketSetActive && window.__pocketSetActive(true);", null);
            }
        }
        startWatchdog();
        if (remoteDesired && allowedHost != null && remotePort >= 1024) {
            remoteClient.configure(allowedHost, remotePort, ServerDiscovery.getSavedToken(this));
            remoteClient.connect();
        }
    }

    @Override
    protected void onPause() {
        running = false;
        // Release held synthetic mouse/keys and close remote TCP immediately when app leaves foreground
        if (remoteClient != null) {
            remoteClient.disconnect();
        }
        if (webView != null) {
            if (pageLoaded) {
                webView.evaluateJavascript("window.__pocketSetActive && window.__pocketSetActive(false);", null);
            }
            webView.onPause();
        }
        try {
            unregisterReceiver(netReceiver);
        } catch (Exception ignored) {}
        try {
            unregisterReceiver(batteryReceiver);
        } catch (Exception ignored) {}
        wakeWatchdog();
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        running = false;
        if (remoteClient != null) {
            remoteClient.disconnect();
        }
        wakeWatchdog();
        if (webView != null) {
            try {
                webView.destroy();
            } catch (Exception ignored) {}
            webView = null;
        }
        super.onDestroy();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus && immersiveMode) {
            applyImmersivePref();
        }
    }

    @Override
    public void onBackPressed() {
        // Conventional back behavior: return to Overview tab first; if already at Overview, close app normally.
        if (webView != null && pageLoaded) {
            webView.evaluateJavascript("window.__pocketBack ? window.__pocketBack() : false", new android.webkit.ValueCallback<String>() {
                @Override
                public void onReceiveValue(String value) {
                    if (!"true".equals(value)) {
                        PocketActivity.super.onBackPressed();
                    }
                }
            });
            return;
        }
        super.onBackPressed();
    }

    private Intent registerReceiverCompat(BroadcastReceiver receiver, IntentFilter filter) {
        if (Build.VERSION.SDK_INT >= 33) {
            // Context.RECEIVER_NOT_EXPORTED = 4 (system broadcasts like ACTION_BATTERY_CHANGED / CONNECTIVITY_ACTION work safely)
            return registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED);
        }
        return registerReceiver(receiver, filter);
    }

    private void applyImmersivePref() {
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                try {
                    View decor = getWindow().getDecorView();
                    if (immersiveMode) {
                        int flags = View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                                | View.SYSTEM_UI_FLAG_FULLSCREEN
                                | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                                | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                                | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                                | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY;
                        decor.setSystemUiVisibility(flags);
                    } else {
                        decor.setSystemUiVisibility(View.SYSTEM_UI_FLAG_VISIBLE);
                    }
                    applyInsetsPadding();
                } catch (Exception ignored) {}
            }
        });
    }

    private void applyKeepScreenOnPref() {
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                if (keepScreenOn) {
                    getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                } else {
                    getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                }
            }
        });
    }

    private void applyOrientationPref() {
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                if ("portrait".equals(orientationMode)) {
                    setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_PORTRAIT);
                } else if ("landscape".equals(orientationMode)) {
                    setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE);
                } else {
                    setRequestedOrientation(ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
                }
            }
        });
    }

    private void applyWindowBrightnessPref() {
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                try {
                    WindowManager.LayoutParams lp = getWindow().getAttributes();
                    if (windowBrightnessPct < 0) {
                        lp.screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE;
                    } else {
                        int clamped = Math.max(5, Math.min(100, windowBrightnessPct));
                        lp.screenBrightness = clamped / 100.0f;
                    }
                    getWindow().setAttributes(lp);
                } catch (Exception ignored) {}
            }
        });
    }

    private void showOverlay(final boolean visible, final String title, final String detail, final String meta) {
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                if (title != null) statusTitle.setText(title);
                if (detail != null) statusDetail.setText(detail);
                if (meta != null) statusMeta.setText(meta);
                statusOverlay.setVisibility(visible ? View.VISIBLE : View.GONE);
            }
        });
    }

    private void loadServerUrl(final String baseUrl) {
        try {
            Uri parsed = Uri.parse(baseUrl);
            String host = parsed.getHost();
            if (!ServerDiscovery.isPrivateLanIp(host)) {
                return;
            }
            allowedHost = host;
        } catch (Exception e) {
            return;
        }
        currentUrl = baseUrl;
        pageError = false;
        pageLoaded = false;
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                statusTitle.setText("Conectando a " + baseUrl);
                statusDetail.setText("Carregando CardDeck Pocket...");
                webView.stopLoading();
                String targetUrl = baseUrl + "/pocket";
                String token = ServerDiscovery.getSavedToken(PocketActivity.this);
                if (token != null && token.length() > 0) {
                    Map<String, String> headers = new HashMap<String, String>();
                    headers.put("X-CardDeck-Token", token);
                    webView.loadUrl(targetUrl, headers);
                } else {
                    webView.loadUrl(targetUrl);
                }
            }
        });
    }

    private void wakeWatchdog() {
        synchronized (watchdogLock) {
            watchdogLock.notifyAll();
        }
    }

    private void startWatchdog() {
        if (watchdogThread != null && watchdogThread.isAlive()) {
            wakeWatchdog();
            return;
        }
        watchdogThread = new Thread(new Runnable() {
            @Override
            public void run() {
                runWatchdogLoop();
            }
        }, "PocketWatchdog");
        watchdogThread.setDaemon(true);
        watchdogThread.start();
    }

    private void runWatchdogLoop() {
        int attempt = 0;
        int fails = 0;
        while (running) {
            try {
                if (!pageLoaded || currentUrl == null) {
                    attempt++;
                    showOverlay(true,
                            "Procurando CardDeck Companion...",
                            "Tentativa #" + attempt + " — Descoberta UDP (47322)",
                            Build.MODEL + "  •  " + ServerDiscovery.getLocalWifiIp(PocketActivity.this));
                    String found = ServerDiscovery.discoverServer(PocketActivity.this, attempt == 1);
                    if (found != null) {
                        attempt = 0;
                        fails = 0;
                        JSONObject health = ServerDiscovery.probeHealthInfo(found, 1800);
                        updateRemotePortFromHealth(found, health);
                        loadServerUrl(found);
                        sleepWatchdog(3500);
                    } else {
                        remoteClient.disconnect();
                        sleepWatchdog(Math.min(6000L, 1800L + attempt * 900L));
                    }
                } else {
                    JSONObject health = ServerDiscovery.probeHealthInfo(currentUrl, 2000);
                    if (health != null) {
                        fails = 0;
                        updateRemotePortFromHealth(currentUrl, health);
                        sleepWatchdog(6000);
                    } else {
                        fails++;
                        if (fails >= 2) {
                            remoteClient.disconnect();
                            String rediscovered = ServerDiscovery.discoverServer(PocketActivity.this, false);
                            if (rediscovered != null) {
                                JSONObject h2 = ServerDiscovery.probeHealthInfo(rediscovered, 1800);
                                updateRemotePortFromHealth(rediscovered, h2);
                                fails = 0;
                                if (!rediscovered.equals(currentUrl)) {
                                    loadServerUrl(rediscovered);
                                }
                            }
                        }
                        sleepWatchdog(4000);
                    }
                }
            } catch (Exception e) {
                Log.w(TAG, "Watchdog exception: " + e.getMessage());
                sleepWatchdog(3000);
            }
        }
    }

    private void updateRemotePortFromHealth(String baseUrl, JSONObject health) {
        if (health == null) return;
        int prPort = health.optInt("pocket_remote_port", 0);
        remotePort = (prPort >= 1024 && prPort <= 65535) ? prPort : 0;
        if (remotePort > 0 && allowedHost != null) {
            remoteClient.configure(allowedHost, remotePort, ServerDiscovery.getSavedToken(this));
            if (remoteDesired && running) {
                remoteClient.connect();
            }
        } else {
            remoteClient.disconnect();
        }
    }

    private void sleepWatchdog(long ms) {
        synchronized (watchdogLock) {
            if (!running) return;
            try {
                watchdogLock.wait(ms);
            } catch (InterruptedException ignored) {}
        }
    }

    private void updateBatteryFromIntent(Intent intent) {
        if (intent == null) return;
        int lvl = intent.getIntExtra(BatteryManager.EXTRA_LEVEL, -1);
        int scale = intent.getIntExtra(BatteryManager.EXTRA_SCALE, 100);
        if (lvl >= 0 && scale > 0) {
            batteryLevel = Math.max(0, Math.min(100, (lvl * 100) / scale));
        }
        int status = intent.getIntExtra(BatteryManager.EXTRA_STATUS, -1);
        int plugged = intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0);
        batteryCharging = (status == BatteryManager.BATTERY_STATUS_CHARGING
                || status == BatteryManager.BATTERY_STATUS_FULL
                || plugged != 0);
        if (plugged == BatteryManager.BATTERY_PLUGGED_AC) {
            powerSource = "AC";
        } else if (plugged == BatteryManager.BATTERY_PLUGGED_USB) {
            powerSource = "USB";
        } else {
            powerSource = "BAT";
        }
        batteryMv = intent.getIntExtra(BatteryManager.EXTRA_VOLTAGE, 0);
        batteryTempTenths = intent.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, 0);
    }

    private final class PocketJsBridge {
        @JavascriptInterface
        public String getDeviceInfo() {
            try {
                JSONObject o = new JSONObject();
                o.put("model", Build.MODEL != null ? Build.MODEL : "Android");
                o.put("manufacturer", Build.MANUFACTURER != null ? Build.MANUFACTURER : "");
                o.put("android_release", Build.VERSION.RELEASE != null ? Build.VERSION.RELEASE : "");
                o.put("sdk_int", Build.VERSION.SDK_INT);
                o.put("level", batteryLevel);
                o.put("charging", batteryCharging);
                o.put("source", powerSource);
                o.put("mv", batteryMv);
                o.put("temp_c", Math.round(batteryTempTenths) / 10.0);
                o.put("brightness", windowBrightnessPct);
                o.put("immersive", immersiveMode);
                o.put("keep_screen_on", keepScreenOn);
                o.put("orientation", orientationMode);
                o.put("has_token", ServerDiscovery.getSavedToken(PocketActivity.this) != null);
                o.put("device_id", getPocketPrefs().getString(KEY_DEVICE_ID, ""));
                o.put("remote_port", remotePort);
                o.put("remote_state", remoteClient != null ? remoteClient.getState() : "OFFLINE");
                o.put("remote_detail", remoteClient != null ? remoteClient.getStateDetail() : "");
                return o.toString();
            } catch (Exception e) {
                return "{}";
            }
        }

        @JavascriptInterface
        public int setWindowBrightness(int pct) {
            int val = (pct < 0) ? -1 : Math.max(5, Math.min(100, pct));
            windowBrightnessPct = val;
            getPocketPrefs().edit().putInt(KEY_WIN_BRIGHTNESS, val).apply();
            applyWindowBrightnessPref();
            return val;
        }

        @JavascriptInterface
        public boolean setImmersive(boolean enabled) {
            immersiveMode = enabled;
            getPocketPrefs().edit().putBoolean(KEY_IMMERSIVE, enabled).apply();
            applyImmersivePref();
            return immersiveMode;
        }

        @JavascriptInterface
        public boolean setKeepScreenOn(boolean enabled) {
            keepScreenOn = enabled;
            getPocketPrefs().edit().putBoolean(KEY_KEEP_SCREEN, enabled).apply();
            applyKeepScreenOnPref();
            return keepScreenOn;
        }

        @JavascriptInterface
        public String setOrientation(String mode) {
            String clean = (mode == null) ? "auto" : mode.trim().toLowerCase();
            if (!("auto".equals(clean) || "portrait".equals(clean) || "landscape".equals(clean))) {
                clean = "auto";
            }
            orientationMode = clean;
            getPocketPrefs().edit().putString(KEY_ORIENTATION, clean).apply();
            applyOrientationPref();
            return orientationMode;
        }

        @JavascriptInterface
        public boolean savePairing(String token, String deviceId) {
            if (token == null || token.trim().length() < 16) return false;
            ServerDiscovery.saveToken(PocketActivity.this, token.trim());
            if (deviceId != null && deviceId.trim().length() > 0) {
                getPocketPrefs().edit().putString(KEY_DEVICE_ID, deviceId.trim()).apply();
            }
            if (allowedHost != null && remotePort >= 1024) {
                remoteClient.configure(allowedHost, remotePort, token.trim());
            }
            return true;
        }

        @JavascriptInterface
        public void clearPairing() {
            remoteDesired = false;
            remoteClient.disconnect();
            SharedPreferences sp = getSharedPreferences("carddeck_display_prefs", Context.MODE_PRIVATE);
            sp.edit().remove("provisioned_auth_token").apply();
            getPocketPrefs().edit().remove(KEY_DEVICE_ID).apply();
        }

        @JavascriptInterface
        public void triggerRediscover() {
            pageLoaded = false;
            wakeWatchdog();
        }

        @JavascriptInterface
        public void remoteConnect() {
            remoteDesired = true;
            if (allowedHost != null && remotePort >= 1024) {
                remoteClient.configure(allowedHost, remotePort, ServerDiscovery.getSavedToken(PocketActivity.this));
                remoteClient.connect();
            }
        }

        @JavascriptInterface
        public void remoteDisconnect() {
            remoteDesired = false;
            remoteClient.disconnect();
        }

        @JavascriptInterface
        public void remoteMove(int dx, int dy) {
            remoteClient.queueMove(dx, dy);
        }

        @JavascriptInterface
        public void remoteButton(String btn, boolean down) {
            remoteClient.queueButton(btn, down);
        }

        @JavascriptInterface
        public void remoteClick(String btn) {
            remoteClient.queueClick(btn);
        }

        @JavascriptInterface
        public void remoteScroll(int dx, int dy) {
            remoteClient.queueScroll(dx, dy);
        }

        @JavascriptInterface
        public void remoteText(String text) {
            remoteClient.queueText(text);
        }

        @JavascriptInterface
        public void remoteKey(String keyName, String mode) {
            remoteClient.queueKey(keyName, mode);
        }

        @JavascriptInterface
        public void remoteReleaseAll() {
            remoteClient.queueReleaseAll();
        }
    }
}
