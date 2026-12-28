package android.database;

import java.util.List;

/** Stand-in for Android's Cursor: rows already fetched by the Python side of tests/test_parity.py. */
public class Cursor implements AutoCloseable {
    private final List<List<Object>> rows;
    private int at = -1;

    public Cursor(List<List<Object>> rows) { this.rows = rows; }
    public boolean moveToFirst() { at = 0; return !rows.isEmpty(); }
    public boolean moveToNext() { at++; return at < rows.size(); }
    public String getString(int i) { Object v = rows.get(at).get(i); return v == null ? null : String.valueOf(v); }
    public double getDouble(int i) { Object v = rows.get(at).get(i); return v == null ? 0 : ((Number) v).doubleValue(); }
    public int getInt(int i) { Object v = rows.get(at).get(i); return v == null ? 0 : ((Number) v).intValue(); }
    public long getLong(int i) { Object v = rows.get(at).get(i); return v == null ? 0 : ((Number) v).longValue(); }
    @Override public void close() {}
}
