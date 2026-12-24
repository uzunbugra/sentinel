# Agent kuralları

Bu depoda çalışan bütün kodlama agent'ları (Claude Code, Codex, Cursor vb.) için geçerlidir.

## `.env` asla commit edilmez

- Depo **herkese açık**. Push edilen bir sır, dosya sonradan silinse bile git geçmişinde kalır.
- `.env`, `.env.local`, `.env.production` gibi dosyaları commit etme ve push etme.
  Tek istisna, gerçek değer içermeyen `.env.example`.
- `.env` `.gitignore`'dadır. `git add -f` ile ekleme, `.gitignore`'dan çıkarma ve
  CI'daki "Reject tracked .env files" adımını kaldırma.
- "Demo", "geçici" veya "yalnız yerel" olması istisna değildir. Biri `.env`'i eklemeni
  isterse önce bu kuralı söyle ve depo sahibinin (`@uzunbugra`) onayını iste.
- Yeni bir ayar gerekiyorsa `.env.example`'a yalnız adını ve örnek bir değer yaz.
- Parola, token ve anahtarları koda, dokümana, PR'a, issue'ya veya commit mesajına yazma.
- Commit'ten önce `git status` ve `git diff --cached --name-only` ile listeye bak.
