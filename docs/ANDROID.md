# Engenharia dos APKs Android (Java Puro, Zero Dependências)

Os dois aplicativos Android do CardDeck — **CardDeck Studio** (`com.carddeck.display`) e **CardDeck Pocket** (`com.carddeck.pocket`) — foram construídos diretamente sobre as APIs nativas do Android SDK, **sem Gradle, Android Studio, Kotlin, AndroidX, AppCompat ou qualquer biblioteca externa**.

## 1. Por que compilar diretamente com as ferramentas do SDK?

No contexto deste projeto, essa escolha resolve problemas concretos:
- **Compatibilidade real com Android 4.2.2 (API 17):** bibliotecas modernas do ecossistema AndroidX/Material já encerraram o suporte à API 17 há anos.
- **Tamanho mínimo e RAM reduzida:** no Genesis GT-1440 (`758 MB` RAM), evitar megabytes de classes auxiliares mantém o APK abaixo de `30 KB` e o processo total em ~`31,9 MB` PSS.
- **Compilação em poucos segundos:** sem daemon Gradle nem downloads de centenas de MB em cache.
- **Base compartilhada sem duplicação:** `pocket/android-pocket/build.ps1` compila diretamente `ServerDiscovery.java` de `tablet/android-kiosk/src/com/carddeck/display/ServerDiscovery.java`, compartilhando descoberta UDP `47322`, validação estrita de IP LAN privado e persistência de URL/token entre Studio e Pocket.

## 2. Cadeia de Compilação Exata

Ambos os scripts ([tablet/android-kiosk/build.ps1](../tablet/android-kiosk/build.ps1) e [pocket/android-pocket/build.ps1](../pocket/android-pocket/build.ps1)) executam exatamente 6 passos:

```text
1. aapt2 compile  ──▶ compila res/ em resources.zip
2. aapt2 link     ──▶ vincula AndroidManifest.xml + resources.zip + android.jar (gera R.java e app-unaligned.apk)
3. javac          ──▶ compila *.java (incluindo R.java e ServerDiscovery.java) com --release 8
4. d8             ──▶ converte .class em classes.dex (--min-api 17 no Studio / --min-api 21 no Pocket)
5. zip + zipalign ──▶ injeta classes.dex no APK e alinha em 4 bytes (zipalign -f -p 4)
6. apksigner      ──▶ assina com keystore local (v1+v2 no Studio; v1+v2+v3 no Pocket) e verifica assinatura
```

## 3. Comparativo Técnico: Studio vs. Pocket

| Característica | CardDeck Studio (`CardDeckDisplay.apk`) | CardDeck Pocket (`CardDeckPocket.apk`) |
| --- | --- | --- |
| **Package** | `com.carddeck.display` | `com.carddeck.pocket` |
| **Versão atual** | `0.7.1` (`versionCode=4`) | `0.8.0` (`versionCode=1`) |
| **`minSdkVersion` / `targetSdkVersion`** | `17` / `17` (Android 4.2.2+) | `21` / `34` (Android 5.0+ até Android 17 / API 37) |
| **Perfil de uso** | Terminal dedicado / Home Launcher / BootReceiver | App Android convencional (sem HOME, sem boot, fecha normalmente) |
| **Assinatura** | APK Signature Scheme v1 + v2 | APK Signature Scheme v1 + v2 + v3 |
| **Tamanho do APK atual** | **`28,4 KB`** (`29.075` bytes) | **`32,5 KB`** (`33.245` bytes) |
| **Consumo de memória medido** | **`31,9 MB` PSS** (`32.694 kB` no Genesis GT-1440, Android 4.2.2) | **`83,4 MB` PSS** (`85.370 kB` no Motorola Edge 60 Fusion, Android 17, WebView Chromium 158 64-bit) |
| **Canal nativo de entrada** | `MouseBridgeClient` (`PC → Tablet`, TCP `:47323`, `CursorOverlayView`) | `PocketRemoteClient` (`Smartphone → PC`, TCP `:47324`, coalescido) |
| **Ponte JS (`@JavascriptInterface`)** | `CardDeckDevice` (bateria local + brilho da janela + `Sleep` 1%) | `CardDeckPocket` (bateria/janela, imersivo, orientação, pareamento, TCP remoto) |

## 4. Evolução Histórica do APK Studio (Tamanho vs. Memória)

Para transparência, diferenciamos explicitamente medições históricas das medições atuais, assim como **tamanho do APK em disco** vs. **memória PSS (Proportional Set Size)**:

| Versão | Recursos adicionados no APK Studio | Tamanho do APK | Memória PSS no GT-1440 |
| --- | --- | --- | --- |
| `v0.5.0` / `v0.6.0` | Kiosk WebView, UDP discovery `47322`, watchdog, token ADB, BootReceiver | `20,4 KB` | `30,9–31,9 MB` PSS |
| `v0.6.1` / `v0.7.0` | + `MouseBridgeClient` + `CursorOverlayView` nativo (Canvas) | `24,4 KB` | `31,4 MB` PSS |
| `v0.7.1` (atual) | + `ACTION_BATTERY_CHANGED` + controle físico de backlight (`5..100%` e `1%` em `Sleep`) | **`28,4 KB`** | **`31,9 MB` PSS** |

> **Nota sobre memória (PSS vs. RSS):** `PSS` (reportado por `dumpsys meminfo`) representa a memória real proporcional atribuída ao processo, incluindo a fatia compartilhada do motor WebView do sistema. No Android 17 (64-bit), o motor Chromium 158 em si já consome uma base significativamente maior (~83 MB PSS) do que o WebKit 534 de 32-bit do Android 4.2.2 (~32 MB PSS), mesmo com ambos os APKs pesando ~30 KB.

## 5. Chaves de Assinatura Locais

Nenhuma chave privada de assinatura é versionada no repositório (`*.keystore` está no `.gitignore`).
- Ao rodar `build.ps1` pela primeira vez, uma keystore local autoassinada é gerada automaticamente em `build/`.
- Quem desejar manter uma chave própria persistente pode configurar `CARDDECK_KEYSTORE`, `CARDDECK_KEY_ALIAS` e `CARDDECK_KEYSTORE_PASS` antes de compilar.
