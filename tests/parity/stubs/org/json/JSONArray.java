package org.json;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** The parts of Android's org.json.JSONArray that Words.java uses. */
public class JSONArray {
    final List<Object> list;

    public JSONArray(List<?> values) { list = new ArrayList<>(values); }

    public JSONArray(String text) throws JSONException {
        Object v = Json.parse(text);
        if (!(v instanceof List)) throw new JSONException("not an array");
        list = Json.cast(v);
    }

    public int length() { return list.size(); }
    public List<Object> values() { return new ArrayList<>(list); }

    public String getString(int i) throws JSONException {
        Object v = list.get(i);
        if (v == null) throw new JSONException("null");
        return String.valueOf(v);
    }

    public String optString(int i) { return i < list.size() && list.get(i) != null ? String.valueOf(list.get(i)) : ""; }

    public JSONArray getJSONArray(int i) throws JSONException {
        JSONArray a = optJSONArray(i);
        if (a == null) throw new JSONException("not an array");
        return a;
    }

    public JSONArray optJSONArray(int i) {
        Object v = i < list.size() ? list.get(i) : null;
        return v instanceof List ? new JSONArray((List<?>) v) : null;
    }

    public JSONObject optJSONObject(int i) {
        Object v = i < list.size() ? list.get(i) : null;
        return v instanceof Map ? new JSONObject(Json.<Map<String, Object>>cast(v)) : null;
    }

    public JSONObject getJSONObject(int i) throws JSONException {
        JSONObject o = optJSONObject(i);
        if (o == null) throw new JSONException("not an object");
        return o;
    }

    @Override public String toString() { return Json.write(list); }
}
