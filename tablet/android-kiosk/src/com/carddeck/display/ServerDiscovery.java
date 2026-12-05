package com.carddeck.display;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.DhcpInfo;
import android.net.wifi.WifiManager;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.InetAddress;
import java.net.URL;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

/**
 * Discovers the local LAN CardDeck Companion server via UDP broadcast (47322),
 * verifies reachability with /api/health, and persists the last valid server URL.
 * Strictly restricted to private LAN IPv4 addresses.
 */
public final class ServerDiscovery {
    private static final String TAG = "CardDeckDiscovery";
    private static final String PREFS_NAME = "carddeck_display_prefs";
    private static final String KEY_LAST_URL = "last_server_url";
    private static final String KEY_LAST_HOST = "last_server_host";
    private static final String KEY_AUTH_TOKEN = "provisioned_auth_token";
    private static final String KEY_BRIGHTNESS = "saved_brightness_pct";

    public static final int DEFAULT_HTTP_PORT = 47321;
    public static final int DISCOVERY_UDP_PORT = 47322;
    private static final String DISCOVERY_MAGIC = "CARDDECK_DISCOVER_V1";

    private ServerDiscovery() {}

    public static int getSavedBrightness(Context ctx) {
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        int val = prefs.getInt(KEY_BRIGHTNESS, 40);
        if (val < 5) return 5;
        if (val > 100) return 100;
        return val;
    }

    public static void saveBrightness(Context ctx, int pct) {
        int clamped = Math.max(5, Math.min(100, pct));
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        prefs.edit().putInt(KEY_BRIGHTNESS, clamped).commit();
    }

    public static String getSavedToken(Context ctx) {
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        return prefs.getString(KEY_AUTH_TOKEN, null);
    }

    public static void saveToken(Context ctx, String token) {
        if (token == null || token.trim().length() < 16) return;
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        prefs.edit().putString(KEY_AUTH_TOKEN, token.trim()).commit();
    }

    public static String getSavedUrl(Context ctx) {
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        return prefs.getString(KEY_LAST_URL, null);
    }

    public static void saveUrl(Context ctx, String url, String host) {
        SharedPreferences prefs = ctx.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
        SharedPreferences.Editor ed = prefs.edit();
        ed.putString(KEY_LAST_URL, url);
        if (host != null) {
            ed.putString(KEY_LAST_HOST, host);
        }
        ed.commit();
    }

    public static String getLocalWifiIp(Context ctx) {
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm == null) return "NO-WIFI";
            DhcpInfo dhcp = wm.getDhcpInfo();
            if (dhcp == null || dhcp.ipAddress == 0) return "WAITING-DHCP";
            return intToIp(dhcp.ipAddress);
        } catch (Exception e) {
            return "UNKNOWN";
        }
    }

    public static boolean isPrivateLanIp(String ip) {
        if (ip == null) return false;
        if (ip.startsWith("192.168.") || ip.startsWith("10.") || ip.startsWith("169.254.") || ip.equals("127.0.0.1")) {
            return true;
        }
        if (ip.startsWith("172.")) {
            String[] parts = ip.split("\\.");
            if (parts.length == 4) {
                try {
                    int second = Integer.parseInt(parts[1]);
                    return second >= 16 && second <= 31;
                } catch (NumberFormatException ignored) {
                    return false;
                }
            }
        }
        return false;
    }

    public static boolean probeHealth(String baseUrl, int timeoutMs) {
        return probeHealthInfo(baseUrl, timeoutMs) != null;
    }

    /**
     * Probes /api/health and returns the JSON object if healthy, or null otherwise.
     */
    public static JSONObject probeHealthInfo(String baseUrl, int timeoutMs) {
        if (baseUrl == null || baseUrl.length() == 0) return null;
        HttpURLConnection conn = null;
        try {
            URL url = new URL(baseUrl + "/api/health");
            if (!isPrivateLanIp(url.getHost())) {
                return null;
            }
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(timeoutMs);
            conn.setReadTimeout(timeoutMs);
            conn.setUseCaches(false);
            int code = conn.getResponseCode();
            if (code != 200) {
                return null;
            }
            BufferedReader reader = new BufferedReader(new InputStreamReader(conn.getInputStream(), "UTF-8"));
            StringBuilder sb = new StringBuilder();
            String line;
            while ((line = reader.readLine()) != null) {
                sb.append(line);
            }
            reader.close();
            JSONObject obj = new JSONObject(sb.toString());
            if (obj.optBoolean("ok", false) && "carddeck-display".equals(obj.optString("service"))) {
                return obj;
            }
            return null;
        } catch (Exception e) {
            return null;
        } finally {
            if (conn != null) {
                conn.disconnect();
            }
        }
    }

    /**
     * Tries the last known server first; if unreachable, broadcasts UDP discovery on LAN
     * (both directed subnet broadcast and 255.255.255.255) and probes discovered candidates.
     */
    public static String discoverServer(Context ctx, boolean preferSaved) {
        String saved = getSavedUrl(ctx);
        if (preferSaved && saved != null && probeHealth(saved, 1500)) {
            return saved;
        }

        List<String> candidates = queryUdpDiscovery(ctx);
        for (int i = 0; i < candidates.size(); i++) {
            String url = candidates.get(i);
            if (probeHealth(url, 1800)) {
                try {
                    String host = new URL(url).getHost();
                    saveUrl(ctx, url, host);
                } catch (Exception ignored) {}
                return url;
            }
        }

        if (!preferSaved && saved != null && probeHealth(saved, 1500)) {
            return saved;
        }
        return null;
    }

    private static List<String> queryUdpDiscovery(Context ctx) {
        Set<String> urls = new LinkedHashSet<String>();
        DatagramSocket socket = null;
        try {
            socket = new DatagramSocket();
            socket.setBroadcast(true);
            socket.setSoTimeout(1600);

            byte[] payload = DISCOVERY_MAGIC.getBytes("UTF-8");
            List<InetAddress> targets = getBroadcastAddresses(ctx);
            for (int i = 0; i < targets.size(); i++) {
                try {
                    DatagramPacket pkt = new DatagramPacket(payload, payload.length, targets.get(i), DISCOVERY_UDP_PORT);
                    socket.send(pkt);
                } catch (Exception e) {
                    Log.w(TAG, "UDP send failed to " + targets.get(i) + ": " + e.getMessage());
                }
            }

            long deadline = System.currentTimeMillis() + 1800;
            byte[] buf = new byte[2048];
            while (System.currentTimeMillis() < deadline) {
                DatagramPacket resp = new DatagramPacket(buf, buf.length);
                try {
                    socket.receive(resp);
                } catch (Exception timeout) {
                    break;
                }
                String text = new String(resp.getData(), 0, resp.getLength(), "UTF-8").trim();
                parseDiscoveryPacket(text, resp.getAddress().getHostAddress(), urls);
            }
        } catch (Exception e) {
            Log.w(TAG, "UDP discovery error: " + e.getMessage());
        } finally {
            if (socket != null) {
                socket.close();
            }
        }
        return new ArrayList<String>(urls);
    }

    private static void parseDiscoveryPacket(String jsonText, String senderIp, Set<String> outUrls) {
        try {
            JSONObject obj = new JSONObject(jsonText);
            if (!"carddeck-display".equals(obj.optString("service"))) {
                return;
            }
            int port = obj.optInt("port", DEFAULT_HTTP_PORT);
            if (port < 1024 || port > 65535) {
                port = DEFAULT_HTTP_PORT;
            }
            if (isPrivateLanIp(senderIp)) {
                outUrls.add("http://" + senderIp + ":" + port);
            }
            JSONArray ips = obj.optJSONArray("ips");
            if (ips != null) {
                for (int i = 0; i < ips.length(); i++) {
                    String ip = ips.optString(i, "");
                    if (isPrivateLanIp(ip)) {
                        outUrls.add("http://" + ip + ":" + port);
                    }
                }
            }
        } catch (Exception ignored) {
        }
    }

    private static List<InetAddress> getBroadcastAddresses(Context ctx) {
        List<InetAddress> list = new ArrayList<InetAddress>();
        try {
            WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
            if (wm != null) {
                DhcpInfo dhcp = wm.getDhcpInfo();
                if (dhcp != null && dhcp.ipAddress != 0) {
                    int mask = dhcp.netmask != 0 ? dhcp.netmask : 0x00FFFFFF; // /24 little-endian fallback
                    int bcast = (dhcp.ipAddress & mask) | ~mask;
                    list.add(InetAddress.getByName(intToIp(bcast)));
                }
            }
        } catch (Exception ignored) {}
        try {
            list.add(InetAddress.getByName("255.255.255.255"));
        } catch (Exception ignored) {}
        return list;
    }

    private static String intToIp(int ip) {
        return (ip & 0xFF) + "."
                + ((ip >> 8) & 0xFF) + "."
                + ((ip >> 16) & 0xFF) + "."
                + ((ip >> 24) & 0xFF);
    }
}
