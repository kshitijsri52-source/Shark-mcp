package in.btcvoice;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Settings. The alert key is encrypted with a key that lives in the phone's secure hardware and cannot be copied out. */
final class Vault {
    private static final String ALIAS = "btcvoice", STORE = "AndroidKeyStore";
    final SharedPreferences p;

    Vault(Context c) { p = c.getSharedPreferences("v", Context.MODE_PRIVATE); }

    private static SecretKey lock() throws Exception {
        KeyStore s = KeyStore.getInstance(STORE); s.load(null);
        if (s.containsAlias(ALIAS)) return (SecretKey) s.getKey(ALIAS, null);
        KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE);
        g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
        return g.generateKey();
    }

    boolean setKey(String key) {
        try {
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.ENCRYPT_MODE, lock());
            byte[] iv = c.getIV(), d = c.doFinal(key.getBytes(StandardCharsets.UTF_8)), all = Arrays.copyOf(iv, iv.length + d.length);
            System.arraycopy(d, 0, all, iv.length, d.length);
            return p.edit().putString("key", Base64.encodeToString(all, Base64.NO_WRAP)).putLong("last", 0).commit();
        } catch (Exception e) { return false; }
    }

    String key() {
        try {
            byte[] all = Base64.decode(p.getString("key", ""), Base64.NO_WRAP);
            if (all.length < 13) return "";
            Cipher c = Cipher.getInstance("AES/GCM/NoPadding"); c.init(Cipher.DECRYPT_MODE, lock(), new GCMParameterSpec(128, all, 0, 12));
            return new String(c.doFinal(all, 12, all.length - 12), StandardCharsets.UTF_8);
        } catch (Exception e) { return ""; }
    }

    String address() { return p.getString("address", ""); }
    boolean on() { return p.getBoolean("on", false); }
    boolean quiet() { return p.getBoolean("quiet", true); }
    boolean ready() { return !address().isEmpty() && Core.goodKey(key()); }
}
