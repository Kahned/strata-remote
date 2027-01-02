package dev.strata.remote;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.text.InputType;
import android.webkit.CookieManager;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;

/**
 * Full-screen shell around Strata Remote: the real Strata UI in a WebView,
 * no browser chrome. Nothing is discovered and nothing is broadcast - on
 * first launch the app asks for the server address and the access key, and
 * remembers both. Long-press the screen to change them (new PC IP, rotated
 * key). No network traffic beyond the WebView itself.
 */
public class MainActivity extends Activity {

    private static final int BG = 0xFF15171C; // matches the Strata Remote gate page
    private static final int FILE_CHOOSER_REQUEST = 1001;

    private WebView web;
    private ValueCallback<Uri[]> fileChooserCallback;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BG);
        web = new WebView(this);
        web.setBackgroundColor(BG);
        root.addView(web);
        setContentView(root);

        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setDomStorageEnabled(true);
        CookieManager.getInstance().setAcceptCookie(true);
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient() {
            /** Strata's attach button is an <input type="file">; without this
             *  override the picker never opens (a browser does it for us, a
             *  WebView needs the app to launch the system picker itself). */
            @Override
            public boolean onShowFileChooser(WebView view,
                                             ValueCallback<Uri[]> callback,
                                             FileChooserParams params) {
                if (fileChooserCallback != null) {
                    fileChooserCallback.onReceiveValue(null);
                }
                fileChooserCallback = callback;
                Intent intent;
                try {
                    intent = params.createIntent();
                } catch (Exception e) {
                    fileChooserCallback = null;
                    return false;
                }
                try {
                    startActivityForResult(intent, FILE_CHOOSER_REQUEST);
                } catch (Exception e) {
                    fileChooserCallback = null;
                    return false;
                }
                return true;
            }
        });

        web.setOnLongClickListener(v -> {
            showSetupDialog(false);
            return true;
        });

        String saved = prefs().getString("url", "");
        if (saved.isEmpty()) {
            showSetupDialog(true); // first launch: ask for address + key
        } else {
            load();
        }
    }

    private android.content.SharedPreferences prefs() {
        return getSharedPreferences("sr", MODE_PRIVATE);
    }

    /** Set the gate cookie from the stored key, then load the app. */
    private void load() {
        String url = prefs().getString("url", "");
        String key = prefs().getString("key", "");
        if (!url.isEmpty()) {
            if (!key.isEmpty()) {
                // A stale key (rotated on the PC) just shows the unlock form.
                CookieManager.getInstance().setCookie(url, "strata_key=" + key);
            }
            web.loadUrl(url);
        }
    }

    /**
     * Address + key dialog. On first launch it is required; via long-press it
     * can also be dismissed to keep what is already loaded.
     */
    private void showSetupDialog(boolean required) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (20 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad / 2, pad, 0);

        final EditText url = new EditText(this);
        url.setHint("http://<PC IP>:<Strata Remote Port>");
        url.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        url.setImeOptions(android.view.inputmethod.EditorInfo.IME_FLAG_NO_PERSONALIZED_LEARNING);
        box.addView(url);

        final EditText key = new EditText(this);
        key.setHint("Access key");
        key.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        key.setText(prefs().getString("key", ""));
        box.addView(key);

        new AlertDialog.Builder(this)
                .setTitle("Strata Remote")
                .setView(box)
                .setCancelable(!required)
                .setPositiveButton("Connect", (d, w) -> {
                    String u = url.getText().toString().trim();
                    if (u.isEmpty()) return;
                    prefs().edit()
                            .putString("url", u)
                            .putString("key", key.getText().toString().trim())
                            .apply();
                    load();
                })
                .setNegativeButton(required ? "" : "Cancel", null)
                .show();
        // Focus the address field immediately so the user can type right away.
        url.requestFocus();
    }

    /** Hand the picked file(s) back to the page. */
    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (requestCode == FILE_CHOOSER_REQUEST) {
            Uri[] results = null;
            if (resultCode == RESULT_OK && data != null) {
                ClipData clip = data.getClipData();
                if (clip != null) {
                    results = new Uri[clip.getItemCount()];
                    for (int i = 0; i < clip.getItemCount(); i++) {
                        results[i] = clip.getItemAt(i).getUri();
                    }
                } else if (data.getDataString() != null) {
                    results = new Uri[]{Uri.parse(data.getDataString())};
                }
            }
            if (fileChooserCallback != null) {
                fileChooserCallback.onReceiveValue(results);
                fileChooserCallback = null;
            }
        } else {
            super.onActivityResult(requestCode, resultCode, data);
        }
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }
}