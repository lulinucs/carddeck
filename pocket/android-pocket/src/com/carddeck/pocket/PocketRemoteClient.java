package com.carddeck.pocket;

import android.util.Base64;
import android.util.Log;

import com.carddeck.display.ServerDiscovery;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.Socket;
import java.util.ArrayDeque;
import java.util.Deque;

/**
 * Low-latency authenticated LAN TCP client for CardDeck Pocket Remote (Smartphone -> PC).
 *
 * - Coalesces relative touchpad moves in memory (zero queue buildup).
 * - Preserves exact order of clicks, scroll events, special keys, and Unicode text.
 * - Never logs typed text content.
 * - Automatically sends release-all (R) and closes cleanly when paused or closed.
 */
public final class PocketRemoteClient {
    private static final String TAG = "CardDeckPocketRemote";
    private static final int MAX_EVENT_QUEUE = 64;

    public interface StateListener {
        void onRemoteStateChanged(String state, String detail);
    }

    private final StateListener listener;
    private final Object lock = new Object();

    private volatile boolean active = false;
    private volatile String state = "OFFLINE";
    private volatile String stateDetail = "";
    private volatile String host = null;
    private volatile int port = 0;
    private volatile String token = null;

    private Socket socket = null;
    private Thread ioThread = null;

    private int seq = 0;
    private int pendingDx = 0;
    private int pendingDy = 0;
    private int pendingScrollX = 0;
    private int pendingScrollY = 0;
    private final Deque<String> discreteQueue = new ArrayDeque<String>(MAX_EVENT_QUEUE);

    public PocketRemoteClient(StateListener listener) {
        this.listener = listener;
    }

    public String getState() {
        return state;
    }

    public String getStateDetail() {
        return stateDetail;
    }

    public void configure(String targetHost, int targetPort, String authToken) {
        synchronized (lock) {
            this.host = targetHost;
            this.port = targetPort;
            this.token = authToken;
        }
    }

    public void connect() {
        synchronized (lock) {
            if (host == null || port < 1024 || port > 65535 || !ServerDiscovery.isPrivateLanIp(host)) {
                setState("DISABLED", "Remote server unavailable");
                return;
            }
            if (token == null || token.trim().length() < 16) {
                setState("UNAUTHORIZED", "Device not paired");
                return;
            }
            if (active && ioThread != null && ioThread.isAlive()) {
                lock.notifyAll();
                return;
            }
            active = true;
            pendingDx = 0;
            pendingDy = 0;
            pendingScrollX = 0;
            pendingScrollY = 0;
            discreteQueue.clear();
            seq = 0;
            ioThread = new Thread(new Runnable() {
                @Override
                public void run() {
                    runLoop();
                }
            }, "PocketRemoteTCP");
            ioThread.setDaemon(true);
            ioThread.start();
        }
    }

    public void disconnect() {
        Socket sToClose;
        synchronized (lock) {
            active = false;
            pendingDx = 0;
            pendingDy = 0;
            pendingScrollX = 0;
            pendingScrollY = 0;
            discreteQueue.clear();
            sToClose = socket;
            socket = null;
            lock.notifyAll();
        }
        if (sToClose != null) {
            try {
                OutputStream out = sToClose.getOutputStream();
                out.write(("R " + (++seq) + "\n").getBytes("US-ASCII"));
                out.flush();
            } catch (Exception ignored) {}
            try {
                sToClose.close();
            } catch (Exception ignored) {}
        }
        setState("OFFLINE", "");
    }

    public void queueMove(int dx, int dy) {
        if (!active) return;
        synchronized (lock) {
            pendingDx = clamp(pendingDx + dx, -240, 240);
            pendingDy = clamp(pendingDy + dy, -240, 240);
            lock.notifyAll();
        }
    }

    public void queueScroll(int dx, int dy) {
        if (!active) return;
        synchronized (lock) {
            pendingScrollX = clamp(pendingScrollX + dx, -1200, 1200);
            pendingScrollY = clamp(pendingScrollY + dy, -1200, 1200);
            lock.notifyAll();
        }
    }

    public void queueButton(String btn, boolean down) {
        if (!active || btn == null) return;
        String b = btn.trim().toUpperCase();
        if (!("L".equals(b) || "R".equals(b) || "M".equals(b))) return;
        enqueueDiscrete("B {SEQ} " + b + " " + (down ? "D" : "U"));
    }

    public void queueClick(String btn) {
        if (!active || btn == null) return;
        String b = btn.trim().toUpperCase();
        if (!("L".equals(b) || "R".equals(b) || "M".equals(b))) return;
        enqueueDiscrete("C {SEQ} " + b);
    }

    public void queueKey(String keyName, String mode) {
        if (!active || keyName == null || mode == null) return;
        String k = keyName.trim().toLowerCase();
        String m = mode.trim().toUpperCase();
        if (k.length() == 0 || k.length() > 16) return;
        if (!("P".equals(m) || "D".equals(m) || "U".equals(m))) return;
        enqueueDiscrete("K {SEQ} " + k + " " + m);
    }

    public void queueText(String text) {
        if (!active || text == null || text.length() == 0) return;
        try {
            byte[] utf8 = text.getBytes("UTF-8");
            // Chunk to <= 96 bytes per frame so server cap (128 bytes) is always respected
            int offset = 0;
            while (offset < utf8.length) {
                int len = Math.min(96, utf8.length - offset);
                // Avoid splitting multi-byte UTF-8 sequence
                while (len > 1 && (offset + len) < utf8.length && ((utf8[offset + len] & 0xC0) == 0x80)) {
                    len--;
                }
                String b64 = Base64.encodeToString(utf8, offset, len, Base64.NO_WRAP);
                enqueueDiscrete("T {SEQ} " + b64);
                offset += len;
            }
        } catch (Exception ignored) {}
    }

    public void queueReleaseAll() {
        if (!active) return;
        enqueueDiscrete("R {SEQ}");
    }

    private void enqueueDiscrete(String template) {
        synchronized (lock) {
            if (discreteQueue.size() >= MAX_EVENT_QUEUE) {
                discreteQueue.pollFirst();
            }
            discreteQueue.addLast(template);
            lock.notifyAll();
        }
    }

    private void runLoop() {
        int backoffMs = 800;
        while (active) {
            String targetHost;
            int targetPort;
            String authTok;
            synchronized (lock) {
                targetHost = host;
                targetPort = port;
                authTok = token;
            }
            if (targetHost == null || targetPort < 1024 || authTok == null || authTok.length() < 16) {
                setState("OFFLINE", "");
                return;
            }

            Socket s = null;
            try {
                setState("CONNECTING", targetHost + ":" + targetPort);
                s = new Socket();
                s.connect(new InetSocketAddress(targetHost, targetPort), 2500);
                s.setTcpNoDelay(true);
                s.setSoTimeout(3000);

                OutputStream out = s.getOutputStream();
                BufferedReader in = new BufferedReader(new InputStreamReader(s.getInputStream(), "US-ASCII"));

                out.write(("AUTH " + authTok + "\n").getBytes("US-ASCII"));
                out.flush();

                String reply = in.readLine();
                if (reply == null) {
                    throw new Exception("Closed during AUTH");
                }
                if (reply.startsWith("ERR FORBIDDEN_REMOTE")) {
                    setState("DENIED", "Remote input permission required on PC");
                    active = false;
                    return;
                }
                if (reply.startsWith("ERR UNAUTHORIZED")) {
                    setState("UNAUTHORIZED", "Device token rejected or revoked");
                    active = false;
                    return;
                }
                if (reply.startsWith("ERR BUSY")) {
                    setState("BUSY", "Another Pocket device is active");
                    sleepQuiet(2000);
                    continue;
                }
                if (!reply.startsWith("OK ")) {
                    throw new Exception("Unexpected AUTH reply: " + reply);
                }

                synchronized (lock) {
                    socket = s;
                    seq = 0;
                    backoffMs = 800;
                }
                setState("CONNECTED", targetHost + ":" + targetPort);

                // Reader thread listens for BUSY / REVOKED / ACK notifications from server
                final Socket curSock = s;
                final BufferedReader reader = in;
                Thread rxThread = new Thread(new Runnable() {
                    @Override
                    public void run() {
                        try {
                            curSock.setSoTimeout(0);
                            String line;
                            while (active && (line = reader.readLine()) != null) {
                                if ("BUSY".equals(line)) {
                                    setState("BUSY", "PC mouse is active on Genesis");
                                } else if (line.startsWith("ERR REVOKED")) {
                                    setState("DENIED", "Permission revoked on PC");
                                    active = false;
                                    break;
                                } else if (line.startsWith("A ") && "BUSY".equals(state)) {
                                    setState("CONNECTED", targetHost + ":" + targetPort);
                                }
                            }
                        } catch (Exception ignored) {
                        } finally {
                            synchronized (lock) {
                                if (socket == curSock) {
                                    socket = null;
                                }
                                lock.notifyAll();
                            }
                        }
                    }
                }, "PocketRemoteRX");
                rxThread.setDaemon(true);
                rxThread.start();

                long lastPing = System.currentTimeMillis();
                while (active) {
                    int dx;
                    int dy;
                    int sx;
                    int sy;
                    String discrete;
                    synchronized (lock) {
                        if (socket != curSock) {
                            break;
                        }
                        if (pendingDx == 0 && pendingDy == 0 && pendingScrollX == 0 && pendingScrollY == 0 && discreteQueue.isEmpty()) {
                            long now = System.currentTimeMillis();
                            long waitMs = Math.max(50L, 1500L - (now - lastPing));
                            try {
                                lock.wait(waitMs);
                            } catch (InterruptedException ignored) {}
                        }
                        if (!active || socket != curSock) {
                            break;
                        }
                        dx = pendingDx;
                        dy = pendingDy;
                        pendingDx = 0;
                        pendingDy = 0;
                        sx = pendingScrollX;
                        sy = pendingScrollY;
                        pendingScrollX = 0;
                        pendingScrollY = 0;
                        discrete = discreteQueue.pollFirst();
                    }

                    StringBuilder batch = new StringBuilder();
                    if (dx != 0 || dy != 0) {
                        batch.append("M ").append(++seq).append(' ').append(dx).append(' ').append(dy).append('\n');
                    }
                    if (sx != 0 || sy != 0) {
                        batch.append("W ").append(++seq).append(' ').append(sx).append(' ').append(sy).append('\n');
                    }
                    if (discrete != null) {
                        batch.append(discrete.replace("{SEQ}", String.valueOf(++seq))).append('\n');
                    }

                    long now = System.currentTimeMillis();
                    if (batch.length() == 0 && (now - lastPing) >= 1400L) {
                        batch.append("P ").append(++seq).append('\n');
                        lastPing = now;
                    } else if (batch.length() > 0 && (now - lastPing) >= 1400L) {
                        batch.append("P ").append(++seq).append('\n');
                        lastPing = now;
                    }

                    if (batch.length() > 0) {
                        out.write(batch.toString().getBytes("US-ASCII"));
                        out.flush();
                    }
                }
            } catch (Exception e) {
                Log.w(TAG, "Pocket Remote TCP error: " + e.getMessage());
                if (active) {
                    setState("OFFLINE", "Reconnecting...");
                }
            } finally {
                synchronized (lock) {
                    if (socket == s) {
                        socket = null;
                    }
                }
                if (s != null) {
                    try {
                        s.close();
                    } catch (Exception ignored) {}
                }
            }

            if (active) {
                sleepQuiet(backoffMs);
                backoffMs = Math.min(4000, backoffMs + 600);
            }
        }
    }

    private void setState(String newState, String detail) {
        boolean changed = !newState.equals(this.state) || !detail.equals(this.stateDetail);
        this.state = newState;
        this.stateDetail = detail;
        if (changed && listener != null) {
            listener.onRemoteStateChanged(newState, detail);
        }
    }

    private static int clamp(int v, int lo, int hi) {
        return v < lo ? lo : (v > hi ? hi : v);
    }

    private void sleepQuiet(long ms) {
        synchronized (lock) {
            if (!active) return;
            try {
                lock.wait(ms);
            } catch (InterruptedException ignored) {}
        }
    }
}
