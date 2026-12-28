package org.json;

import java.util.List;
import java.util.Map;

/** The parts of Android's org.json.JSONObject that Words.java uses. */
public class JSONObject {
    final Map<String, Object> map;

    JSONObject(Map<String, Object> map) { this.map = map; }

    public JSONObject(String text) throws JSONException {
        Object v = Json.parse(text);
        if (!(v instanceof Map)) throw new JSONException("not an object");
        map = Json.cast(v);
    }

    public boolean has(String key) { return map.containsKey(key); }

    public long getLong(String key) throws JSONException {
        Object v = map.get(key);
        if (!(v instanceof Number)) throw new JSONException(key);
        return ((Number) v).longValue();
    }

    public String getString(String key) throws JSONException {
        Object v = map.get(key);
        if (v == null) throw new JSONException(key);
        return String.valueOf(v);
    }

    public String optString(String key) { return optString(key, ""); }
    public String optString(String key, String fallback) { Object v = map.get(key); return v == null ? fallback : String.valueOf(v); }

    public JSONArray getJSONArray(String key) throws JSONException {
        JSONArray a = optJSONArray(key);
        if (a == null) throw new JSONException(key);
        return a;
    }

    public JSONArray optJSONArray(String key) { Object v = map.get(key); return v instanceof List ? new JSONArray((List<?>) v) : null; }
    public JSONObject optJSONObject(String key) { Object v = map.get(key); return v instanceof Map ? new JSONObject(Json.<Map<String, Object>>cast(v)) : null; }
    public static String quote(String s) { return Json.write(s); }
    @Override public String toString() { return Json.write(map); }
}
