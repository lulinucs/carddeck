package com.carddeck.display;

import android.content.Context;
import android.os.Handler;
import android.os.SystemClock;
import android.util.Log;
import android.view.MotionEvent;
import android.webkit.WebView;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;

/**
 * Low-latency authenticated LAN TCP client for CardDeck Mouse Bridge (API 17+).
 * - Independent from HTTP dashboard polling.
 * - Connects only to verified private LAN companion host using provisioned auth token.
 * - Renders cursor on CursorOverlayView (zero WebView redraws on move).
 * - Dispatches local MotionEvents directly inside the app's WebView (no global injection).
 */
public final class MouseBridgeClient {
    private static final String TAG = "CardDeckMouse";

    private final Context context;
    private final Handler uiHandler;
    private final WebView webView;
    private final CursorOverlayView cursorView;

    private volatile boolean active = false;
    private volatile String targetHost = null;
    private volatile int targetPort = 0;
    private volatile Socket currentSocket = null;
    private Thread workerThread = null;

    private long lastMoveSeq = -1;
    private long lastDownTime = 0;

    public MouseBridgeClient(Context ctx, Handler uiHandler, WebView webView, CursorOverlayView cursorView) {
        this.context = ctx;
        this.uiHandler = uiHandler;
        this.webView = webView;
        this.cursorView = cursorView;
    }

    public synchronized void configure(String host, int port) {
        if (host == null || port < 1024 || port > 65535 || !ServerDiscovery.isPrivateLanIp(host)) {
            stop();
            return;
        }
        boolean changed = !host.equals(targetHost) || port != targetPort;
        targetHost = host;
        targetPort = port;
        if (!active) {
            active = true;
            workerThread = new Thread(new Runnable() {
                @Override
                public void run() {
                    runLoop();
                }
            }, "CardDeckMouseClient");
            workerThread.setDaemon(true);
            workerThread.start();
        } else if (changed) {
            closeSocketQuietly();
        }
    }

    public synchronized void notifyPauseAndStop() {
        sendRawQuietly("R\n");
        stop();
    }

    public synchronized void stop() {
        active = false;
        closeSocketQuietly();
        hideCursorOnUi();
        if (workerThread != null) {
            workerThread.interrupt();
            workerThread = null;
        }
    }

    private void closeSocketQuietly() {
        Socket s = currentSocket;
        currentSocket = null;
        if (s != null) {
            try {
                s.close();
            } catch (Exception ignored) {}
        }
    }

    private void sendRawQuietly(String line) {
        Socket s = currentSocket;
        if (s == null) return;
        try {
            OutputStream os = s.getOutputStream();
            os.write(line.getBytes("US-ASCII"));
            os.flush();
        } catch (Exception ignored) {}
    }

    private void hideCursorOnUi() {
        uiHandler.post(new Runnable() {
            @Override
            public void run() {
                cursorView.hideCursor();
            }
        });
    }

    private void runLoop() {
        int backoffMs = 1500;
        while (active) {
            String host = targetHost;
            int port = targetPort;
            String token = ServerDiscovery.getSavedToken(context);

            if (host == null || port <= 0 || token == null || token.length() < 16) {
                sleepQuietly(2500);
                continue;
            }

            Socket sock = null;
            try {
                sock = new Socket();
                sock.connect(new InetSocketAddress(host, port), 2500);
                sock.setTcpNoDelay(true);
                sock.setSoTimeout(3500);
                currentSocket = sock;

                OutputStream os = sock.getOutputStream();
                os.write(("AUTH " + token + "\n").getBytes("US-ASCII"));
                os.flush();

                BufferedReader reader = new BufferedReader(
                        new InputStreamReader(sock.getInputStream(), "US-ASCII")
                );
                String authResp = reader.readLine();
                if (authResp == null || !authResp.startsWith("OK ")) {
                    Log.w(TAG, "Mouse Bridge auth failed: " + authResp);
                    closeSocketQuietly();
                    sleepQuietly(5000);
                    continue;
                }

                Log.i(TAG, "Mouse Bridge connected to " + host + ":" + port + " (" + authResp + ")");
                backoffMs = 1500;
                lastMoveSeq = -1;

                String line;
                while (active && (line = reader.readLine()) != null) {
                    handlePacket(line.trim(), os);
                }
            } catch (Exception e) {
                if (active) {
                    Log.d(TAG, "Mouse Bridge link closed: " + e.getMessage());
                }
            } finally {
                closeSocketQuietly();
                hideCursorOnUi();
            }

            if (active) {
                sleepQuietly(backoffMs);
                backoffMs = Math.min(6000, backoffMs + 1000);
            }
        }
    }

    private void handlePacket(String line, OutputStream os) {
        if (line.length() == 0) return;
        char kind = line.charAt(0);

        if (kind == 'P') {
            String seqStr = line.length() > 2 ? line.substring(2).trim() : "0";
            try {
                os.write(("A " + seqStr + "\n").getBytes("US-ASCII"));
                os.flush();
            } catch (Exception ignored) {}
            return;
        }

        if (kind == 'X') {
            hideCursorOnUi();
            return;
        }

        if (kind != 'M' && kind != 'E' && kind != 'D' && kind != 'U') {
            return;
        }

        String[] parts = line.split(" ");
        if (parts.length != 4) return;
        final long seq;
        final int x10k;
        final int y10k;
        try {
            seq = Long.parseLong(parts[1]);
            x10k = Integer.parseInt(parts[2]);
            y10k = Integer.parseInt(parts[3]);
        } catch (NumberFormatException ignored) {
            return;
        }
        if (x10k < 0 || x10k > 10000 || y10k < 0 || y10k > 10000) {
            return;
        }

        if (kind == 'M') {
            if (seq <= lastMoveSeq) {
                return; // Discard out-of-order/old moves
            }
            lastMoveSeq = seq;
            uiHandler.post(new Runnable() {
                @Override
                public void run() {
                    float px = (x10k * webView.getWidth()) / 10000f;
                    float py = (y10k * webView.getHeight()) / 10000f;
                    cursorView.showCursor(px, py);
                }
            });
            return;
        }

        if (kind == 'E') {
            lastMoveSeq = seq;
            uiHandler.post(new Runnable() {
                @Override
                public void run() {
                    float px = (x10k * webView.getWidth()) / 10000f;
                    float py = (y10k * webView.getHeight()) / 10000f;
                    cursorView.showCursor(px, py);
                }
            });
            return;
        }

        if (kind == 'D' || kind == 'U') {
            final boolean isDown = (kind == 'D');
            uiHandler.post(new Runnable() {
                @Override
                public void run() {
                    int w = webView.getWidth();
                    int h = webView.getHeight();
                    if (w <= 0 || h <= 0) return;
                    float px = (x10k * w) / 10000f;
                    float py = (y10k * h) / 10000f;
                    cursorView.setPressedState(isDown, px, py);

                    long now = SystemClock.uptimeMillis();
                    if (isDown) {
                        lastDownTime = now;
                    }
                    long downTime = (lastDownTime > 0 && (now - lastDownTime) < 5000) ? lastDownTime : now;
                    int action = isDown ? MotionEvent.ACTION_DOWN : MotionEvent.ACTION_UP;
                    MotionEvent ev = MotionEvent.obtain(downTime, now, action, px, py, 0);
                    try {
                        webView.dispatchTouchEvent(ev);
                    } finally {
                        ev.recycle();
                    }
                }
            });
        }
    }

    private static void sleepQuietly(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {}
    }
}
