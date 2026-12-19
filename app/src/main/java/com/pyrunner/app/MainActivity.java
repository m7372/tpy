package com.pyrunner.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.Intent;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.OpenableColumns;
import android.util.Log;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class MainActivity extends Activity {

    private static final String TAG = "PyRunner";
    private static final int REQ_OPEN = 1001;
    private static final long POLL_MS = 400L;
    private static final int MAX_CONSOLE_CHARS = 400000;
    private static final Pattern LOCAL_URL =
            Pattern.compile("https?://(?:127\\.0\\.0\\.1|localhost|0\\.0\\.0\\.0)(?::\\d+)?");

    private File scriptsDir;
    private File outDir;
    private File currentScript;
    private String sessionId;
    private boolean running;

    private SharedPreferences prefs;
    private final Handler ui = new Handler(Looper.getMainLooper());
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final StringBuilder consoleText = new StringBuilder();
    private String lastUrl;

    private TextView statusView;
    private TextView consoleView;
    private EditText argsView;
    private EditText codeView;
    private ScrollView consoleScroll;
    private View editorPanel;
    private Button runButton;
    private Button stopButton;
    private Button browserButton;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        prefs = getSharedPreferences("pyrunner", MODE_PRIVATE);
        scriptsDir = new File(getFilesDir(), "scripts");
        outDir = new File(getFilesDir(), "out");
        //noinspection ResultOfMethodCallIgnored
        scriptsDir.mkdirs();
        //noinspection ResultOfMethodCallIgnored
        outDir.mkdirs();

        statusView = findViewById(R.id.statusView);
        consoleView = findViewById(R.id.console);
        argsView = findViewById(R.id.argsInput);
        codeView = findViewById(R.id.codeInput);
        consoleScroll = findViewById(R.id.consoleScroll);
        editorPanel = findViewById(R.id.editorPanel);
        runButton = findViewById(R.id.btnRun);
        stopButton = findViewById(R.id.btnStop);
        browserButton = findViewById(R.id.btnBrowser);

        findViewById(R.id.btnPick).setOnClickListener(v -> pickScript());
        findViewById(R.id.btnFiles).setOnClickListener(v -> showResults());
        findViewById(R.id.btnEdit).setOnClickListener(v -> openEditor());
        findViewById(R.id.btnClear).setOnClickListener(v -> {
            consoleText.setLength(0);
            consoleView.setText("");
        });
        findViewById(R.id.btnSave).setOnClickListener(v -> saveScript());
        findViewById(R.id.btnCloseEditor).setOnClickListener(v -> editorPanel.setVisibility(View.GONE));
        runButton.setOnClickListener(v -> runScript());
        stopButton.setOnClickListener(v -> stopScript());
        browserButton.setOnClickListener(v -> openBrowser());

        copyBundledScripts();
        restoreLastScript();
        handleIntent(getIntent());
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        handleIntent(intent);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_OPEN && resultCode == RESULT_OK && data != null
                && data.getData() != null) {
            importFromUri(data.getData());
        }
    }

    @Override
    protected void onDestroy() {
        io.shutdown();
        super.onDestroy();
    }

    // ------------------------------------------------------------ السكربتات

    private void copyBundledScripts() {
        final String version = "bundle_v1";
        if (prefs.getBoolean(version, false)) {
            return;
        }
        try {
            // 00_map.json يحمل أسماء الملفات كما تظهر للمستخدم (بما فيها العربية)
            JSONArray map = new JSONArray(readAsset("scripts/00_map.json"));
            for (int i = 0; i < map.length(); i++) {
                JSONObject entry = map.getJSONObject(i);
                String asset = entry.getString("asset");
                String name = entry.getString("name");
                File target = new File(scriptsDir, name);
                if (target.exists()) {
                    continue;
                }
                try (InputStream in = getAssets().open("scripts/" + asset);
                     OutputStream out = new FileOutputStream(target)) {
                    copy(in, out);
                }
            }
            prefs.edit().putBoolean(version, true).apply();
        } catch (Exception e) {
            Log.e(TAG, "asset copy failed", e);
        }
    }

    private String readAsset(String path) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (InputStream in = getAssets().open(path)) {
            copy(in, bos);
        }
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    private List<File> scriptFiles() {
        List<File> list = new ArrayList<>();
        File[] files = scriptsDir.listFiles(
                (dir, name) -> name.toLowerCase(Locale.ROOT).endsWith(".py"));
        if (files != null) {
            Arrays.sort(files, (a, b) -> a.getName().compareToIgnoreCase(b.getName()));
            list.addAll(Arrays.asList(files));
        }
        return list;
    }

    private void pickScript() {
        final List<File> scripts = scriptFiles();
        final String[] labels = new String[scripts.size() + 1];
        labels[0] = getString(R.string.pick_import);
        for (int i = 0; i < scripts.size(); i++) {
            labels[i + 1] = scripts.get(i).getName();
        }
        new AlertDialog.Builder(this)
                .setTitle(R.string.pick_title)
                .setItems(labels, (dialog, which) -> {
                    if (which == 0) {
                        pickExternalFile();
                    } else {
                        selectScript(scripts.get(which - 1));
                    }
                })
                .setNegativeButton(R.string.act_cancel, null)
                .show();
    }

    private void pickExternalFile() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT);
        intent.addCategory(Intent.CATEGORY_OPENABLE);
        intent.setType("*/*");
        intent.putExtra(Intent.EXTRA_MIME_TYPES, new String[]{
                "text/x-python", "text/x-script.python", "application/x-python",
                "text/plain", "application/octet-stream"});
        startActivityForResult(intent, REQ_OPEN);
    }

    private void importFromUri(Uri uri) {
        String name = queryName(uri);
        if (name == null || name.trim().isEmpty()) {
            name = "script.py";
        }
        if (!name.toLowerCase(Locale.ROOT).endsWith(".py")) {
            name = name + ".py";
        }
        name = name.replaceAll("[^\\p{L}\\p{N}._-]", "_");
        File target = uniqueFile(name);
        try (InputStream in = getContentResolver().openInputStream(uri)) {
            if (in == null) {
                throw new IOException("openInputStream returned null");
            }
            try (OutputStream out = new FileOutputStream(target)) {
                copy(in, out);
            }
        } catch (Exception e) {
            Log.e(TAG, "import failed", e);
            toast(getString(R.string.import_failed));
            return;
        }
        selectScript(target);
    }

    private void selectScript(File file) {
        currentScript = file;
        prefs.edit().putString("lastScript", file.getName()).apply();
        statusView.setText(file.getName());
        if (editorPanel.getVisibility() == View.VISIBLE) {
            loadCodeIntoEditor();
        }
    }

    private void restoreLastScript() {
        String name = prefs.getString("lastScript", null);
        if (name != null) {
            File f = new File(scriptsDir, name);
            if (f.isFile()) {
                selectScript(f);
                return;
            }
        }
        List<File> scripts = scriptFiles();
        if (!scripts.isEmpty()) {
            selectScript(scripts.get(0));
        }
    }

    private void handleIntent(Intent intent) {
        if (intent == null) {
            return;
        }
        if (Intent.ACTION_VIEW.equals(intent.getAction()) && intent.getData() != null) {
            importFromUri(intent.getData());
        }
    }

    private File uniqueFile(String name) {
        File f = new File(scriptsDir, name);
        if (!f.exists()) {
            return f;
        }
        String base = name;
        String ext = "";
        int dot = name.lastIndexOf('.');
        if (dot > 0) {
            base = name.substring(0, dot);
            ext = name.substring(dot);
        }
        for (int i = 2; i < 1000; i++) {
            f = new File(scriptsDir, base + "-" + i + ext);
            if (!f.exists()) {
                return f;
            }
        }
        return new File(scriptsDir, base + "-" + System.currentTimeMillis() + ext);
    }

    private String queryName(Uri uri) {
        try (Cursor c = getContentResolver().query(uri,
                new String[]{OpenableColumns.DISPLAY_NAME}, null, null, null)) {
            if (c != null && c.moveToFirst()) {
                int idx = c.getColumnIndex(OpenableColumns.DISPLAY_NAME);
                if (idx >= 0) {
                    return c.getString(idx);
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "queryName failed", e);
        }
        String last = uri.getLastPathSegment();
        if (last == null) {
            return null;
        }
        int slash = last.lastIndexOf('/');
        return slash >= 0 ? last.substring(slash + 1) : last;
    }

    // ------------------------------------------------------------ المحرر

    private void openEditor() {
        if (currentScript == null) {
            toast(getString(R.string.no_script));
            return;
        }
        loadCodeIntoEditor();
        editorPanel.setVisibility(View.VISIBLE);
    }

    private void loadCodeIntoEditor() {
        try {
            codeView.setText(readText(currentScript));
        } catch (IOException e) {
            Log.e(TAG, "read failed", e);
            toast(getString(R.string.import_failed));
        }
    }

    private void saveScript() {
        if (currentScript == null) {
            return;
        }
        if (writeText(currentScript, codeView.getText().toString())) {
            toast(getString(R.string.saved));
        } else {
            toast(getString(R.string.save_failed));
        }
    }

    // ------------------------------------------------------------ التشغيل

    private void runScript() {
        if (running) {
            toast(getString(R.string.busy));
            return;
        }
        if (currentScript == null) {
            toast(getString(R.string.no_script));
            return;
        }
        final String path = currentScript.getAbsolutePath();
        final String cwd = outDir.getAbsolutePath();
        final String argsLine = argsView.getText().toString().trim();

        running = true;
        updateButtons();
        statusView.setText(currentScript.getName() + " — " + getString(R.string.running_now));
        appendConsole("\n$ " + currentScript.getName()
                + (argsLine.isEmpty() ? "" : " " + argsLine) + "\n");

        io.execute(() -> {
            String error = null;
            String id = null;
            try {
                if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
                PyObject result = Python.getInstance().getModule("runner")
                        .callAttr("start", path, cwd, argsLine);
                JSONObject json = new JSONObject(result.toString());
                if (json.optBoolean("ok")) {
                    id = json.optString("id");
                } else {
                    error = json.optString("error", "unknown error");
                }
            } catch (Throwable t) {
                Log.e(TAG, "start failed", t);
                error = Log.getStackTraceString(t);
            }
            final String fId = id;
            final String fError = error;
            ui.post(() -> {
                if (fId == null) {
                    running = false;
                    updateButtons();
                    appendConsole("[خطأ] " + fError + "\n");
                    statusView.setText(currentScript == null ? "" : currentScript.getName());
                } else {
                    sessionId = fId;
                    schedulePoll();
                }
            });
        });
    }

    private void schedulePoll() {
        ui.postDelayed(this::pollOnce, POLL_MS);
    }

    private void pollOnce() {
        if (!running || sessionId == null) {
            return;
        }
        final String sid = sessionId;
        io.execute(() -> {
            String text = "";
            boolean done = false;
            int code = -1;
            try {
                PyObject result = Python.getInstance().getModule("runner").callAttr("poll", sid);
                JSONObject json = new JSONObject(result.toString());
                text = json.optString("text", "");
                done = json.optBoolean("done", false);
                code = json.optInt("code", -1);
            } catch (Throwable t) {
                Log.e(TAG, "poll failed", t);
                text = Log.getStackTraceString(t);
                done = true;
            }
            final String fText = text;
            final boolean fDone = done;
            final int fCode = code;
            ui.post(() -> {
                if (!fText.isEmpty()) {
                    appendConsole(fText);
                }
                if (fDone) {
                    running = false;
                    sessionId = null;
                    updateButtons();
                    appendConsole("\n[انتهى — رمز الخروج: " + fCode + "]\n");
                    if (currentScript != null) {
                        statusView.setText(currentScript.getName() + " — " + getString(R.string.finished));
                    }
                } else {
                    schedulePoll();
                }
            });
        });
    }

    private void stopScript() {
        if (!running || sessionId == null) {
            return;
        }
        final String sid = sessionId;
        toast(getString(R.string.stopping));
        io.execute(() -> {
            String error = null;
            try {
                PyObject result = Python.getInstance().getModule("runner").callAttr("stop", sid);
                JSONObject json = new JSONObject(result.toString());
                if (!json.optBoolean("ok")) {
                    error = json.optString("error", "unknown");
                }
            } catch (Throwable t) {
                error = Log.getStackTraceString(t);
            }
            final String fError = error;
            ui.post(() -> {
                if (fError != null) {
                    appendConsole("\n[تعذر الإيقاف: " + fError + "]\n");
                    toast(getString(R.string.stop_failed));
                }
            });
        });
    }

    private void updateButtons() {
        runButton.setEnabled(!running);
        stopButton.setEnabled(running);
    }

    private void appendConsole(String text) {
        consoleText.append(text);
        if (consoleText.length() > MAX_CONSOLE_CHARS) {
            consoleText.delete(0, consoleText.length() - MAX_CONSOLE_CHARS);
        }
        consoleView.setText(consoleText.toString());
        consoleScroll.post(() -> consoleScroll.fullScroll(View.FOCUS_DOWN));
        Matcher matcher = LOCAL_URL.matcher(text);
        while (matcher.find()) {
            lastUrl = matcher.group().replace("0.0.0.0", "127.0.0.1");
            browserButton.setEnabled(true);
            browserButton.setText(getString(R.string.act_browser) + " ✓");
        }
    }

    private void openBrowser() {
        if (lastUrl == null) {
            toast(getString(R.string.no_url));
            return;
        }
        try {
            Intent intent = new Intent(Intent.ACTION_VIEW, Uri.parse(lastUrl));
            startActivity(intent);
        } catch (Exception e) {
            Log.e(TAG, "no browser", e);
            toast(getString(R.string.no_browser));
        }
    }

    // ------------------------------------------------------------ النتائج

    private void showResults() {
        final List<File> files = new ArrayList<>();
        collectResults(outDir, files);
        collectResults(scriptsDir, files);
        if (files.isEmpty()) {
            toast(getString(R.string.no_results));
            return;
        }
        files.sort((a, b) -> Long.compare(b.lastModified(), a.lastModified()));
        String[] labels = new String[files.size()];
        for (int i = 0; i < files.size(); i++) {
            File f = files.get(i);
            labels[i] = f.getName() + "  ·  " + (f.length() / 1024L) + " KB";
        }
        new AlertDialog.Builder(this)
                .setTitle(R.string.results_title)
                .setItems(labels, (dialog, which) -> shareFile(files.get(which)))
                .setNegativeButton(R.string.act_cancel, null)
                .show();
    }

    private void collectResults(File dir, List<File> target) {
        File[] files = dir.listFiles((d, name) -> {
            String lower = name.toLowerCase(Locale.ROOT);
            return lower.endsWith(".m3u") || lower.endsWith(".m3u8")
                    || lower.endsWith(".json") || lower.endsWith(".txt");
        });
        if (files != null) {
            target.addAll(Arrays.asList(files));
        }
    }

    private void shareFile(File file) {
        try {
            String relative = file.getAbsolutePath()
                    .substring(getFilesDir().getAbsolutePath().length() + 1);
            Uri uri = new Uri.Builder()
                    .scheme("content")
                    .authority(SharedFilesProvider.AUTHORITY)
                    .appendEncodedPath(relative)
                    .build();
            Intent intent = new Intent(Intent.ACTION_SEND);
            intent.setType("text/plain");
            intent.putExtra(Intent.EXTRA_STREAM, uri);
            intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
            startActivity(Intent.createChooser(intent, getString(R.string.act_share)));
        } catch (Exception e) {
            Log.e(TAG, "share failed", e);
            toast(getString(R.string.import_failed));
        }
    }

    // ------------------------------------------------------------ أدوات

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
    }

    private static void copy(InputStream in, OutputStream out) throws IOException {
        byte[] buffer = new byte[8192];
        int n;
        while ((n = in.read(buffer)) != -1) {
            out.write(buffer, 0, n);
        }
        out.flush();
    }

    private static String readText(File file) throws IOException {
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        try (InputStream in = new FileInputStream(file)) {
            copy(in, bos);
        }
        return new String(bos.toByteArray(), StandardCharsets.UTF_8);
    }

    private static boolean writeText(File file, String text) {
        try (FileOutputStream out = new FileOutputStream(file)) {
            out.write(text.getBytes(StandardCharsets.UTF_8));
            out.flush();
            return true;
        } catch (IOException e) {
            Log.e(TAG, "write failed", e);
            return false;
        }
    }
}
