package android.content;

/** Stand-in for Android's Context so Words.java compiles on a PC (tests/test_parity.py). Never used. */
public class Context {
    public Context getApplicationContext() { return this; }
}
