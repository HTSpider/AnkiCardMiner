package org.json;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** A small JSON reader and writer behind the stand-in org.json classes. */
final class Json {
    private Json() {}

    @SuppressWarnings("unchecked")
    static <T> T cast(Object o) { return (T) o; }

    static Object parse(String s) throws JSONException {
        int[] at = {0};
        return value(s, at);
    }

    private static void space(String s, int[] at) {
        while (at[0] < s.length() && Character.isWhitespace(s.charAt(at[0]))) at[0]++;
    }

    private static Object value(String s, int[] at) throws JSONException {
        space(s, at);
        if (at[0] >= s.length()) throw new JSONException("unexpected end");
        char c = s.charAt(at[0]);
        if (c == '{') {
            at[0]++;
            Map<String, Object> m = new LinkedHashMap<>();
            space(s, at);
            if (s.charAt(at[0]) == '}') { at[0]++; return m; }
            while (true) {
                space(s, at);
                String key = string(s, at);
                space(s, at);
                at[0]++; // the colon
                m.put(key, value(s, at));
                space(s, at);
                if (s.charAt(at[0]++) == '}') return m;
            }
        }
        if (c == '[') {
            at[0]++;
            List<Object> l = new ArrayList<>();
            space(s, at);
            if (s.charAt(at[0]) == ']') { at[0]++; return l; }
            while (true) {
                l.add(value(s, at));
                space(s, at);
                if (s.charAt(at[0]++) == ']') return l;
            }
        }
        if (c == '"') return string(s, at);
        if (s.startsWith("true", at[0])) { at[0] += 4; return Boolean.TRUE; }
        if (s.startsWith("false", at[0])) { at[0] += 5; return Boolean.FALSE; }
        if (s.startsWith("null", at[0])) { at[0] += 4; return null; }
        int start = at[0];
        while (at[0] < s.length() && "+-0123456789.eE".indexOf(s.charAt(at[0])) >= 0) at[0]++;
        String n = s.substring(start, at[0]);
        if (n.isEmpty()) throw new JSONException("bad value at " + start);
        if (n.matches("-?\\d+")) return Long.parseLong(n);
        return Double.parseDouble(n);
    }

    private static String string(String s, int[] at) throws JSONException {
        if (s.charAt(at[0]) != '"') throw new JSONException("string expected");
        at[0]++;
        StringBuilder b = new StringBuilder();
        while (true) {
            char c = s.charAt(at[0]++);
            if (c == '"') return b.toString();
            if (c != '\\') { b.append(c); continue; }
            char e = s.charAt(at[0]++);
            switch (e) {
                case 'n': b.append('\n'); break;
                case 't': b.append('\t'); break;
                case 'r': b.append('\r'); break;
                case 'b': b.append('\b'); break;
                case 'f': b.append('\f'); break;
                case 'u': b.append((char) Integer.parseInt(s.substring(at[0], at[0] + 4), 16)); at[0] += 4; break;
                default: b.append(e);
            }
        }
    }

    static String write(Object o) {
        if (o == null) return "null";
        if (o instanceof String) {
            StringBuilder b = new StringBuilder("\"");
            for (char c : ((String) o).toCharArray()) {
                if (c == '"' || c == '\\') b.append('\\').append(c);
                else if (c == '\n') b.append("\\n");
                else if (c == '\t') b.append("\\t");
                else if (c == '\r') b.append("\\r");
                else if (c < 0x20) b.append(String.format("\\u%04x", (int) c));
                else b.append(c);
            }
            return b.append('"').toString();
        }
        if (o instanceof Map) {
            StringBuilder b = new StringBuilder("{");
            for (Map.Entry<?, ?> e : ((Map<?, ?>) o).entrySet()) {
                if (b.length() > 1) b.append(',');
                b.append(write(String.valueOf(e.getKey()))).append(':').append(write(e.getValue()));
            }
            return b.append('}').toString();
        }
        if (o instanceof List) {
            StringBuilder b = new StringBuilder("[");
            for (Object v : (List<?>) o) {
                if (b.length() > 1) b.append(',');
                b.append(write(v));
            }
            return b.append(']').toString();
        }
        return String.valueOf(o);
    }
}
