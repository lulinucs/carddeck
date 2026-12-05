package com.carddeck.display;

import android.app.Activity;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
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
import android.view.MotionEvent;
import android.view.View;
import android.view.Window;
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

import java.util.HashMap;
import java.util.Map;

import org.json.JSONObject;

/**
 * Minimal read-only CardDeck Remote Display kiosk activity for legacy Android (API 17+).
 * Acts as dedicated Home Launcher, UDP LAN server discoverer, watchdog, and passive WebView host.
 */
public class MainActivity extends Activity {
    private static final String TAG = "CardDeckDisplay";

    private static final int BG_COLOR = Color.parseColor("#050806");
    private static final int GREEN = Color.parseColor("#38ff80");
    private static final int GREEN_DIM = Color.parseColor("#1cb256");
    private static final int AMBER = Color.parseColor("#ffb81c");

    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private final Object watchdogLock = new Object();

    private WebView webView;
    private CursorOverlayView cursorOverlay;
    private MouseBridgeClient mouseBridgeClient;
    private LinearLayout statusOverlay;
    private TextView statusTitle;
    private TextView statusDetail;
    private TextView statusMeta;

    private volatile boolean running = false;
    private volatile boolean pageLoaded = false;
    private volatile boolean pageError = false;
    private volatile String currentUrl = null;
    private volatile String allowedHost = null;
    private Thread watchdogThread = null;

    // Real tablet battery & window backlight state (zero extra permissions)
    private volatile int batteryLevel = -1;
    private volatile boolean batteryCharging = false;
    private volatile String powerSource = "BAT";
    private volatile int batteryMv = 0;
    private volatile int batteryTempTenths = 0;
    private volatile int brightnessPct = 40;
    private volatile boolean sleepDimmed = false;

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

    private final Runnable keepSystemUiHidden = new Runnable() {
        @Override
        public void run() {
            applyFullscreenFlags();
            if (running) {
                uiHandler.postDelayed(this, 3000);
            }
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        requestWindowFeature(Window.FEATURE_NO_TITLE);
        getWindow().addFlags(
                WindowManager.LayoutParams.FLAG_FULLSCREEN
                        | WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
                        | WindowManager.LayoutParams.FLAG_DISMISS_KEYGUARD
                        | WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED
        );

        buildUi();
        brightnessPct = ServerDiscovery.getSavedBrightness(this);
        applyWindowBrightness(brightnessPct, false);
        updateBatteryFromIntent(registerReceiver(null, new IntentFilter(Intent.ACTION_BATTERY_CHANGED)));
        applyFullscreenFlags();

        // Optional private-LAN hint & provisioned auth token passed via ADB intent extras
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
        if (token != null && token.trim().length() >= 16) {
            ServerDiscovery.saveToken(this, token.trim());
            // Force reload with new provisioned token if already showing a page
            if (currentUrl != null) {
                loadServerUrl(currentUrl);
            }
        }
        String hint = intent.getStringExtra("server_url");
        if (hint != null && hint.startsWith("http://")) {
            Uri u = Uri.parse(hint);
            if (ServerDiscovery.isPrivateLanIp(u.getHost())) {
                ServerDiscovery.saveUrl(this, hint.replaceAll("/+$", ""), u.getHost());
            }
        }
    }

    private void buildUi() {
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BG_COLOR);

        webView = new WebView(this);
        webView.setBackgroundColor(BG_COLOR);
        webView.setScrollBarStyle(View.SCROLLBARS_INSIDE_OVERLAY);
        webView.setHorizontalScrollBarEnabled(false);
        webView.setVerticalScrollBarEnabled(false);

        // Allow simple taps to reach the interactive touch-first UI while keeping kiosk flags enforced.
        webView.setOnTouchListener(new View.OnTouchListener() {
            @Override
            public boolean onTouch(View v, MotionEvent event) {
                if (event.getAction() == MotionEvent.ACTION_UP) {
                    applyFullscreenFlags();
                }
                return false;
            }
        });
        webView.setOnLongClickListener(new View.OnLongClickListener() {
            @Override
            public boolean onLongClick(View v) {
                return true; // Disable text-selection / context menus on legacy touchscreen
            }
        });
        webView.setLongClickable(false);

        try {
            CookieManager.getInstance().setAcceptCookie(true);
        } catch (Exception ignored) {}

        // Strictly scoped local device power/brightness bridge (API 17+ @JavascriptInterface)
        webView.addJavascriptInterface(new DevicePowerBridge(), "CardDeckDevice");

        WebSettings settings = webView.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setCacheMode(WebSettings.LOAD_NO_CACHE);
        settings.setDomStorageEnabled(false);
        settings.setDatabaseEnabled(false);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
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
                        return false; // allow only our discovered local LAN server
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
                Log.w(TAG, "WebView error (" + errorCode + "): " + description);
                pageError = true;
                pageLoaded = false;
                try {
                    view.stopLoading();
                    view.loadUrl("about:blank");
                } catch (Exception ignored) {}
                showOverlay(true,
                        "CARDDECK COMPANION OFFLINE",
                        "RECONNECTING & SCANNING LAN (UDP 47322)...",
                        "TABLET: " + ServerDiscovery.getLocalWifiIp(MainActivity.this)
                                + "  |  LAST: " + safeText(ServerDiscovery.getSavedUrl(MainActivity.this)));
                wakeWatchdog();
            }
        });

        root.addView(webView, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));

        // Lightweight in-app cursor overlay for Mouse Bridge (zero special overlay permissions)
        cursorOverlay = new CursorOverlayView(this);
        root.addView(cursorOverlay, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));
        mouseBridgeClient = new MouseBridgeClient(this, uiHandler, webView, cursorOverlay);

        // Native dark retro overlay (handles server-offline-before-boot & WebView error recovery)
        statusOverlay = new LinearLayout(this);
        statusOverlay.setOrientation(LinearLayout.VERTICAL);
        statusOverlay.setGravity(Gravity.CENTER);
        statusOverlay.setBackgroundColor(BG_COLOR);
        statusOverlay.setPadding(48, 32, 48, 32);

        TextView brand = new TextView(this);
        brand.setText("CARDDECK REMOTE DISPLAY");
        brand.setTextColor(GREEN);
        brand.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        brand.setTextSize(TypedValue.COMPLEX_UNIT_SP, 28);
        brand.setGravity(Gravity.CENTER);
        statusOverlay.addView(brand);

        statusTitle = new TextView(this);
        statusTitle.setText("SEARCHING FOR COMPANION SERVER...");
        statusTitle.setTextColor(AMBER);
        statusTitle.setTypeface(Typeface.MONOSPACE, Typeface.BOLD);
        statusTitle.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        statusTitle.setGravity(Gravity.CENTER);
        statusTitle.setPadding(0, 22, 0, 12);
        statusOverlay.addView(statusTitle);

        statusDetail = new TextView(this);
        statusDetail.setText("UDP LAN DISCOVERY (PORT 47322) — READ-ONLY TERMINAL");
        statusDetail.setTextColor(GREEN_DIM);
        statusDetail.setTypeface(Typeface.MONOSPACE);
        statusDetail.setTextSize(TypedValue.COMPLEX_UNIT_SP, 15);
        statusDetail.setGravity(Gravity.CENTER);
        statusOverlay.addView(statusDetail);

        statusMeta = new TextView(this);
        statusMeta.setText("TABLET: " + ServerDiscovery.getLocalWifiIp(this));
        statusMeta.setTextColor(GREEN_DIM);
        statusMeta.setTypeface(Typeface.MONOSPACE);
        statusMeta.setTextSize(TypedValue.COMPLEX_UNIT_SP, 13);
        statusMeta.setGravity(Gravity.CENTER);
        statusMeta.setPadding(0, 24, 0, 0);
        statusOverlay.addView(statusMeta);

        root.addView(statusOverlay, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
        ));

        setContentView(root);
    }

    @Override
    protected void onResume() {
        super.onResume();
        running = true;
        applyFullscreenFlags();
        uiHandler.removeCallbacks(keepSystemUiHidden);
        uiHandler.postDelayed(keepSystemUiHidden, 1500);
        try {
            registerReceiver(netReceiver, new IntentFilter(ConnectivityManager.CONNECTIVITY_ACTION));
            Intent batSticky = registerReceiver(batteryReceiver, new IntentFilter(Intent.ACTION_BATTERY_CHANGED));
            updateBatteryFromIntent(batSticky);
        } catch (Exception ignored) {}
        applyWindowBrightness(brightnessPct, sleepDimmed);
        startWatchdog();
    }

    @Override
    protected void onPause() {
        running = false;
        if (mouseBridgeClient != null) {
            mouseBridgeClient.notifyPauseAndStop();
        }
        uiHandler.removeCallbacks(keepSystemUiHidden);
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
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            applyFullscreenFlags();
        }
    }

    @Override
    public void onBackPressed() {
        // Kiosk mode: ignore back button
        applyFullscreenFlags();
    }

    private void applyFullscreenFlags() {
        try {
            View decor = getWindow().getDecorView();
            int flags;
            if (Build.VERSION.SDK_INT >= 19) {
                flags = View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LOW_PROFILE
                        | View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                        | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                        | 0x00001000; // SYSTEM_UI_FLAG_IMMERSIVE_STICKY
            } else {
                // On Android 4.2.2 (API 17-18), SYSTEM_UI_FLAG_HIDE_NAVIGATION swallows
                // the very first tap solely to reveal the nav bar. LOW_PROFILE dims the
                // nav bar to subtle dots while delivering every first tap straight to WebView.
                flags = View.SYSTEM_UI_FLAG_LOW_PROFILE
                        | View.SYSTEM_UI_FLAG_FULLSCREEN;
            }
            decor.setSystemUiVisibility(flags);
        } catch (Exception ignored) {}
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
            allowedHost = parsed.getHost();
        } catch (Exception e) {
            return;
        }
        currentUrl = baseUrl;
        pageError = false;
        pageLoaded = false;
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                statusTitle.setText("CONNECTING TO " + baseUrl);
                statusDetail.setText("LOADING CARDDECK CONTROL PANEL...");
                webView.stopLoading();
                String token = ServerDiscovery.getSavedToken(MainActivity.this);
                if (token != null && token.length() > 0) {
                    Map<String, String> headers = new HashMap<String, String>();
                    headers.put("X-CardDeck-Token", token);
                    webView.loadUrl(baseUrl + "/", headers);
                } else {
                    webView.loadUrl(baseUrl + "/");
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
        }, "CardDeckWatchdog");
        watchdogThread.setDaemon(true);
        watchdogThread.start();
    }

    private void runWatchdogLoop() {
        int attempt = 0;
        int consecutiveHealthFails = 0;

        while (running) {
            try {
                if (!pageLoaded || currentUrl == null) {
                    attempt++;
                    String tabletIp = ServerDiscovery.getLocalWifiIp(MainActivity.this);
                    String last = safeText(ServerDiscovery.getSavedUrl(MainActivity.this));
                    showOverlay(true,
                            "SEARCHING FOR CARDDECK COMPANION...",
                            "ATTEMPT #" + attempt + " — UDP DISCOVERY (PORT 47322)",
                            "TABLET: " + tabletIp + "  |  SAVED: " + last);

                    String found = ServerDiscovery.discoverServer(MainActivity.this, attempt == 1);
                    if (found != null) {
                        Log.i(TAG, "Discovered CardDeck server: " + found);
                        attempt = 0;
                        consecutiveHealthFails = 0;
                        loadServerUrl(found);
                        syncMouseBridgeFromHealth(found);
                        sleepWatchdog(3500);
                    } else {
                        if (mouseBridgeClient != null) {
                            mouseBridgeClient.stop();
                        }
                        long waitMs = Math.min(8000L, 2000L + (attempt * 1000L));
                        sleepWatchdog(waitMs);
                    }
                } else {
                    // Page is loaded: periodically verify server health & detect IP changes.
                    JSONObject health = ServerDiscovery.probeHealthInfo(currentUrl, 2000);
                    if (health != null) {
                        consecutiveHealthFails = 0;
                        applyMouseBridgeHealth(currentUrl, health);
                        sleepWatchdog(5000);
                    } else {
                        consecutiveHealthFails++;
                        if (consecutiveHealthFails >= 2) {
                            if (mouseBridgeClient != null) {
                                mouseBridgeClient.stop();
                            }
                            // Server may have moved to a new DHCP IP — run UDP rediscovery.
                            String rediscovered = ServerDiscovery.discoverServer(MainActivity.this, false);
                            if (rediscovered != null) {
                                if (!rediscovered.equals(currentUrl)) {
                                    Log.i(TAG, "Companion IP changed: " + currentUrl + " -> " + rediscovered);
                                    consecutiveHealthFails = 0;
                                    loadServerUrl(rediscovered);
                                    syncMouseBridgeFromHealth(rediscovered);
                                } else {
                                    consecutiveHealthFails = 0;
                                    syncMouseBridgeFromHealth(rediscovered);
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

    private void syncMouseBridgeFromHealth(String baseUrl) {
        JSONObject health = ServerDiscovery.probeHealthInfo(baseUrl, 1500);
        if (health != null) {
            applyMouseBridgeHealth(baseUrl, health);
        }
    }

    private void applyMouseBridgeHealth(String baseUrl, JSONObject health) {
        if (mouseBridgeClient == null || health == null) return;
        int mbPort = health.optInt("mouse_bridge_port", 0);
        if (mbPort >= 1024 && mbPort <= 65535) {
            try {
                String host = Uri.parse(baseUrl).getHost();
                mouseBridgeClient.configure(host, mbPort);
            } catch (Exception ignored) {}
        } else {
            mouseBridgeClient.stop();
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

    private void applyWindowBrightness(final int pct, final boolean dimmed) {
        final int clamped = Math.max(5, Math.min(100, pct));
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                try {
                    WindowManager.LayoutParams lp = getWindow().getAttributes();
                    lp.screenBrightness = dimmed ? 0.01f : (clamped / 100.0f);
                    getWindow().setAttributes(lp);
                } catch (Exception ignored) {}
            }
        });
    }

    private final class DevicePowerBridge {
        @JavascriptInterface
        public String getPowerStatus() {
            try {
                JSONObject o = new JSONObject();
                o.put("level", batteryLevel);
                o.put("charging", batteryCharging);
                o.put("source", powerSource);
                o.put("mv", batteryMv);
                o.put("temp_c", Math.round(batteryTempTenths) / 10.0);
                o.put("brightness", brightnessPct);
                o.put("dimmed", sleepDimmed);
                return o.toString();
            } catch (Exception e) {
                return "{}";
            }
        }

        @JavascriptInterface
        public int setBrightness(int pct) {
            int clamped = Math.max(5, Math.min(100, pct));
            brightnessPct = clamped;
            sleepDimmed = false;
            ServerDiscovery.saveBrightness(MainActivity.this, clamped);
            applyWindowBrightness(clamped, false);
            return clamped;
        }

        @JavascriptInterface
        public void setSleepDim(boolean dim) {
            sleepDimmed = dim;
            applyWindowBrightness(brightnessPct, dim);
        }
    }

    private static String safeText(String s) {
        return (s == null || s.length() == 0) ? "NONE" : s;
    }
}
