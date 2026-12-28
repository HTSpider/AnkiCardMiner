package android.database.sqlite;

import android.database.Cursor;
import java.io.BufferedReader;
import java.io.PrintStream;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

/** Stand-in for Android's SQLite: each query goes to the Python test (stdout "Q\t..."), which answers on stdin. */
public class SQLiteDatabase {
    public static final int OPEN_READONLY = 1, NO_LOCALIZED_COLLATORS = 16;
    private final PrintStream out;
    private final BufferedReader in;

    public SQLiteDatabase(PrintStream out, BufferedReader in) { this.out = out; this.in = in; }

    public synchronized Cursor rawQuery(String sql, String[] args) {
        out.println("Q\t" + org.json.JSONObject.quote(sql) + "\t" + new org.json.JSONArray(Arrays.asList((Object[]) args)));
        out.flush();
        try {
            org.json.JSONArray rows = new org.json.JSONArray(in.readLine());
            List<List<Object>> list = new ArrayList<>();
            for (int i = 0; i < rows.length(); i++) list.add(rows.getJSONArray(i).values());
            return new Cursor(list);
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }
}
