package app.ankicardminer.thor;

import android.database.sqlite.SQLiteDatabase;
import java.io.BufferedReader;
import java.io.FileDescriptor;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Runs the phone's Words.java on sentences from stdin ("S\t...") and prints "R\t" + JSON: each word's text, kind and top entry ids. */
public class WordsRunner {
    public static void main(String[] args) throws Exception {
        PrintStream out = new PrintStream(new FileOutputStream(FileDescriptor.out), true, "UTF-8");
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        Words words = new Words(new SQLiteDatabase(out, in));
        String line;
        while ((line = in.readLine()) != null) {
            if (!line.startsWith("S\t")) continue;
            List<Object> result = new ArrayList<>();
            for (Words.Word w : words.analyse(line.substring(2).replace(' ', '\n'))) {
                List<Object> ids = new ArrayList<>();
                for (int i = 0; i < Math.min(3, w.entries.size()); i++) ids.add(w.entries.get(i).entry.id);
                Map<String, Object> m = new LinkedHashMap<>();
                m.put("text", w.text);
                m.put("kind", w.kind);
                m.put("ids", ids);
                result.add(m);
            }
            out.println("R\t" + new org.json.JSONArray(result));
        }
    }
}
