# my-ai-bot (Ryn + RYN Ultra)

تطبيق ويب (Ryn) مع فريق RYN Ultra (خمس وكلاء ذكاء اصطناعي بنقاش حي). بوت تيليجرام انحذف نهائياً؛ الموقع هو الأساس.

## الملفات
- `bot.py`: نواة الاتصال بالنماذج (Gemini + OpenRouter + Groq) وبيركّب الموقع تلقائياً (`mount_web()`).
- `webapp.py`: واجهة الويب ومساراتها (الدردشة، الصوت، الصور، الذاكرة، حدود النماذج...).
- `ryn_ultra.py` + `ryn_ultra.html`: اجتماع الفريق الحي على `/ultra`.
- `ryn_memory.js`: مكتبة **ذاكرة الجهاز** المشتركة بين الصفحة الرئيسية و`/ultra` (بتنحقن بالصفحتين من السيرفر).
- `visual_brain/`, `image_providers/`, `image_processing/`: توليد وتعديل الصور. `voice/`: الصوت والمحادثة الحية.
- ملاحظة: `ryn_agent.py` و`ryn-desktop/` و`ryn-android/` و`code_intelligence/` **مو موجودين بهالحزمة**. إذا عندك نسخ منهم بالريبو لا تحذفهم عند الرفع.

## التشغيل
```bash
pip install -r requirements.txt
export WEB_PASSWORD=... WEB_SECRET=$(openssl rand -hex 32) GEMINI_API_KEY=...   # الباقي اختياري
python bot.py            # أو على Render:  gunicorn bot:app --workers 1 --threads 8
```
`--threads` ضروري: كل اجتماع Ultra بيفتح اتصال بث (SSE) طول مدة الاجتماع، وبدون threads بيتجمّد الموقع. و`--workers 1` لأنو حالة الطلبات بالذاكرة.

### إعدادات النشر والأمان (مهمة)
| المتغير | شو بيعمل |
|---|---|
| `WEB_SECRET` | مفتاح توقيع الجلسات (نص عشوائي طويل). إذا ما انضاف بيتولّد عشوائي ويتخزّن بـ `RYN_DATA_DIR`. |
| `RYN_DATA_DIR` | مجلد بيانات **دائم** (Render Disk). بدونو سجل Ultra والمحادثات بتنكتب بمجلد مؤقت وبتنمسح مع كل نشر. |
| `TRUSTED_PROXY_HOPS` | كم بروكسي موثوق قدّام التطبيق لتحديد IP العميل بحد محاولات الدخول. الافتراضي `1` (Render مباشرة)، و`2` إذا شغّال عبر Cloudflare (`_worker.js`)، و`0` لتجاهل `X-Forwarded-For`. |
| `LOGIN_GLOBAL_MAX_FAILS` | سقف محاولات الدخول الفاشلة من كل المصادر خلال 10 دقايق (الافتراضي 30). |
| `GEMINI_MODEL` / `GEMINI_DEEP_MODEL` | الافتراضي `gemini-3.8-flash`. الأحدث: `gemini-4-hydrogen` (يومي) و`gemini-4-argon` (تفكير) و`gemini-4-carbon` (الأقوى). |
| `OR_ALLOW_PAID` | بدونو: DeepSeek وKimi بيظهروا أوفلاين بـ Ultra لأنو OpenRouter ما عاد عندو نسخة مجانية منهم. |
| `GROQ_VISION_MODELS` | موديلات رؤية Groq للمدقق البصري. الافتراضي `qwen/qwen3.8-27b` (llama-4 انسحب). |

## ذاكرة الجهاز لكل النماذج (الموقع كامل)
- الذاكرة بتنخزّن **على جهازك** (`localStorage` بالمتصفح) وبتنقرا من الصفحة الرئيسية ومن `/ultra` نفسها، فكل النماذج (Gemini، GPT-OSS، Qwen، DeepSeek، Kimi، Ryn code، والوكلاء الخمسة) بتستفيد منها.
- مع كل طلب المتصفح بيبحث بالذاكرة (عربي مع تجذير، ترتيب حسب الصلة) وبيبعت الأنسب بس (حتى 12 معلومة)، والسيرفر ما بيخزّنها.
- قول بالشات «تذكر أني...» أو «لا تنسى إنو...» وبتنحفظ فوراً. السعة حتى 800 معلومة، وما بتنحفظ الأسرار (مفاتيح/كلمات سر).
- تصدير/استيراد ملف `.json` من لوحة الذاكرة (🧠) بالصفحتين.

## النماذج (تم التحقق منها مقابل الصفحات الرسمية، تشرين الثاني 2026)
- **Gemini**: `gemini-3.8-flash` ← `gemini-4-hydrogen` ← `gemini-3.6-flash` ← `gemini-3.5-flash-lite` ← `gemini-3.1-flash-lite` ← `gemini-3-flash-preview` (+ `gemini-4-argon` و`gemini-4-carbon` و`gemini-3.1-pro-preview` للأسئلة العميقة). `gemini-2.5-flash/pro` ملغيين وانشالو. الأسماء الميتة بتنتخطى وبتنحفظ 30 دقيقة.
- **Groq**: `openai/gpt-oss-120b` و`openai/gpt-oss-20b` و`qwen/qwen3.8-27b`. (انسحبوا من الطبقة المجانية: llama 3.x/4، qwen3 وqwen3.6، kimi، deepseek-distill، gemma2.)
- **OpenRouter**: الاختيار من الكتالوج الحي (`openrouter/free` و`qwen/qwen3.8-27b:free`...).
- **الصوت المباشر**: `gemini-3.8-live` أولاً.

## الاختبارات
```bash
python -m unittest discover -s tests
```

لا تضع المفاتيح بالكود أبداً — كلها متغيرات بيئة (على Render من Environment).

## المنظومة الصوتية الموحدة متعددة اللغات (Multilingual ASR & Neural TTS)
- **محرك النطق العصبي (`tts_engine.py` & `voice/__init__.py`)**:
  - يدعم كتالوج أصوات Microsoft Neural الموثّق متعدد اللغات: العربية بلهجاتها (الشامي السوري `ar-SY-LaithNeural` و`ar-SY-AmanyNeural`، السعودي الفصيح `ar-SA-HamedNeural` و`ar-SA-ZariyahNeural`، المصري `ar-EG-SalmaNeural` و`ar-EG-ShakirNeural`، الإماراتي `ar-AE-HamdanNeural`، الأردني `ar-JO-SanaNeural`)، الإنجليزية (`en-US`, `en-GB`)، الألمانية (`de-DE`)، الفرنسية (`fr-FR`)، الإسبانية (`es-ES`, `es-MX`)، الإيطالية (`it-IT`)، التركية (`tr-TR`)، والبرتغالية (`pt-BR`, `pt-PT`).
  - توجيه تلقائي للغة الرد، تقسيم الجمل الطويلة بدون اقتطاع صامت، والتحقق من تواقيع حاويات الصوت (`MP3` / `WAV` / `OGG`).
  - مسار موحد (`/api/v2/voice/speak`) مستخدم في تطبيق الويب، عميل ويندوز (`ryn-desktop/app/voice.py`)، وتطبيق أندرويد (`VoiceController.kt`).
- **التعرّف الصوتي متعدد اللغات (ASR)**:
  - الوضع الافتراضي `ASR_LANGUAGE=auto` (كشف تلقائي للغة واللهجة ودعم الجمل المختلطة Code-Switching) مع إمكانية اختيار لغة BCP-47 صريحة لكل مستخدم.
- **متغيرات البيئة الصوتية**:
  - `ASR_PROVIDER`: `groq` | `whisper` | `azure` (مزود حقيقي إلزامي في الإنتاج عبر `GROQ_API_KEY` أو `OPENAI_API_KEY` أو `AZURE_SPEECH_KEY`).
  - `ASR_MODEL`: نموذج التفريغ متعدد اللغات (الافتراضي `whisper-large-v3-turbo`).
  - `ASR_LANGUAGE`: `auto` افتراضياً، أو كود BCP-47 مثل `ar-SY`, `en-US`, `de-DE`.
  - `TTS_PROVIDER`: `auto` | `azure` | `edge` | `gtts` (في الوضع التلقائي يفضّل `azure` الرسمي عند توفر `AZURE_SPEECH_KEY` + `AZURE_SPEECH_REGION`، ثم `edge` العصبي، ثم `gtts` كطوارئ أساسي مُعلَم صراحةً).
  - `TTS_DEFAULT_VOICE`: معرّف صوت موثق من الكتالوج (الافتراضي `ar-SY-LaithNeural`).
  - `VOICE_AUTO_READ`: تفعيل القراءة التلقائية للردود (الافتراضي `false`).
  - `VOICE_FEATURE_ENABLED` / `LIVE_VOICE_ENABLED`: أعلام تفعيل ميزات الصوت والمحادثة الحية.


## RYN Ultra — Live Five-Agent Collaboration
- Separate authenticated workspace: `/ultra` (also linked from the main menu).
- Five roles: Gemini (Strategist), GPT / GPT-OSS (Architect), Qwen (Developer), DeepSeek (Reviewer), and Kimi (Context Analyst). Actual provider model IDs are shown in the meeting UI; unavailable providers are marked offline and are never represented by simulated messages.
- The meeting engine runs independent first-pass analysis followed by configurable sequential debate rounds. The transcript is pushed to the browser with Server-Sent Events and saved per web user in SQLite.
- User controls: pause, resume, stop, another round, and instructions to all agents or one named agent.
- Optional ZIP repository inspection is read-only. It skips sensitive/generated/binary paths, enforces archive limits, redacts common inline secrets, and does not extract or modify project files. RYN Ultra currently produces analysis and proposed next steps; it does not apply code patches.
- Reuses the existing provider configuration: `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, and/or `GROQ_API_KEY`. Model overrides: `RYN_ULTRA_GEMINI_MODEL`, `RYN_ULTRA_GPT_MODEL`, `RYN_ULTRA_QWEN_MODEL`, `RYN_ULTRA_DEEPSEEK_MODEL`, `RYN_ULTRA_KIMI_MODEL`.
- Resource controls: `RYN_ULTRA_AGENT_TIMEOUT` (default 90 seconds for OpenAI-compatible agents; Gemini continues using the existing RYN Gemini timeout), `RYN_ULTRA_MAX_OUTPUT_TOKENS` (default 3000 for OpenAI-compatible providers), `RYN_ULTRA_MAX_INPUT_CHARS` (default 70000), `RYN_ULTRA_SESSION_CALL_LIMIT` (default 26), `RYN_ULTRA_DAILY_CALL_LIMIT` (default 40), `RYN_ULTRA_DB_PATH` (optional SQLite path). Also: `RYN_ULTRA_MAX_FALLBACK_MODELS` (default 3 backup models per agent call; each call counts once), `RYN_ULTRA_MAX_PAUSE_SEC` (default 3600; a forgotten paused meeting is stopped). Invalid numeric values fall back to defaults. These are request-count/token ceilings, not a guaranteed monetary cost estimate.
- Provider calls are sequential and the UI shows each completed model response as it arrives. This release streams meeting events, not individual output tokens.

- Prompt budget: when an attached project is large, only the project material is shortened — the task, device memory, round instructions and the discussion transcript are always kept (previously the debate was cut off for GPT/Qwen/DeepSeek/Kimi).
- "Another round" requested during the final report now continues the meeting instead of being lost; session status is `running` while the meeting runs; stop during the report is respected.
- The browser reconnects with `Last-Event-ID`, the server sends an explicit `end` event, and the page ignores duplicate events.
- Device memory (facts the user stored on their own device) is attached per meeting, shown to all five agents and the final report; agents can never write to it.


## Ryn code (بديل Ryn mix)

وضع "Ryn code" بيشغّل **أقوى نموذج مجاني متوفّر له مفتاح**، وإذا خلص حدّو أو انضغط بيتحوّل تلقائياً للنموذج اللي بعدو.

- الترتيب (من الأقوى للأضعف) معرّف بالقائمة `CANDIDATES` بأول ملف `ryn_code.py`؛ عدّلو متل ما بدك.
- بالواجهة: زر عائم 💻 (بيظهر لما تختار Ryn code) بيفتح قائمة النماذج: اسم النموذج، شغّال/خلص الحد/مضغوط، وخط صغير بيوضّح وين وصل بالحد اليومي.
- عدّاد الاستخدام **تقديري** من Ryn نفسو، وحدودو الافتراضية قابلة للتعديل: `RYN_CODE_LIMIT_<KEY>` (مثال: `RYN_CODE_LIMIT_GEMINI_4_CARBON=60`). لما المزوّد يرجّع 429 بنعتمد عليه فوراً.
- الحالة بتنحفظ بـ `RYN_DATA_DIR/ryn_code_state.json` وبتتصفّر كل يوم (UTC).
- نقطة الحالة: `GET /api/ryn-code/status`. الاختبارات: `tests/test_ryn_code.py` و`tests/test_ryn_code_flow.py`.

### مزودين Ryn code (من قائمة awesome-free-llm-apis، تحقق 18 تشرين الأول 2026)

| المزوّد | متغير المفتاح | ملاحظة |
|---|---|---|
| Google Gemini / Groq / OpenRouter / Mistral | `GEMINI_API_KEY` / `GROQ_API_KEY` / `OPENROUTER_API_KEY` / `MISTRAL_API_KEY` | حدود مجانية دائمة. نماذج OpenRouter المجانية بتتقاسم حد واحد (50 طلب/يوم) |
| **SambaNova Cloud** (جديد) | `SAMBANOVA_API_KEY` | DeepSeek V3.1 وGPT-OSS 120B وLlama 3.3 70B |
| **Cloudflare Workers AI** | `CLOUDFLARE_API_TOKEN` + `CLOUDFLARE_ACCOUNT_ID` | 10,000 Neurons/يوم مشتركة بين كل نماذجو |
| **Cohere** | `COHERE_API_KEY` | مفتاح تجريبي مجاني، غير مسموح للاستخدام التجاري |

تخطّيت: Cerebras (رصيد تجريبي بيحتاج بطاقة وبينتهي)، Hugging Face (ما عاد في رصيد مجاني)، GitHub Models (انسحب بـ 30 تموز 2026).

### تخصيص ومهارات Ryn code

زر **🎛️ تخصيص** (بأعلى قائمة المحادثات) بيفتح صفحة بتبويبين:

- **المهارات** (بشكل Gemini): قسم "نشطة" وقسم "مقترحة". زر ＋ بيفعّل مهارة، وزر ⋯ بيفتح (تعطيل / تعديل / حذف).
- **إضافة مهارتك**: زر ＋ بأعلى الصفحة. بتكتب الاسم والتعليمات، أو بترفع ملف `.md` / `.txt` (بيقرا `SKILL.md` بما فيه `name:` و`description:`).
- **الذاكرة**: نفس الذاكرة المحلية اللي كانت قبل.

المهارات (الجاهزة والمخصّصة) بتنحفظ على جهازك وبتنضاف للطلب **بس لما يكون Ryn code مختار**. السيرفر بيتحقق من القائمة المسموحة للجاهزة، وبيحدّ المخصّصة (5 مهارات، 8000 حرف للوحدة، 16000 مجموع) — `ryn_code.py`.

### محرّك الهندسة (Ryn code المحترف) — `ryn_engineer.py`

بيشتغل تلقائياً على كل طلب برمجي بوضع Ryn code (الدردشة العادية ما بتتأثر):

1. **بروتوكول لكل مهمة** (كتابة / تصحيح / فحص أمني / مراجعة / شرح / مشروع طويل) بيروح كـ system prompt: فهم أول، كود كامل بدون اختصار، أمان افتراضي، تتبّع ذهني قبل الجواب، سبب الخطأ الجذري، الخ.
2. **أدلّة قبل الجواب:** كود المستخدم بينفحص بـ `ryn_guard.py` (بايثون، تحليل AST + تتبّع المدخلات) وبفاحص JS خفيف، والنتائج بتروح للنموذج كـ "أدلّة لازم يأكدها أو ينفيها".
3. **إكمال تلقائي** لما الكود الطويل ينقطع (حتى 3 مرات).
4. **فحص آلي بعد الجواب:** صيغة Python وJSON وBash وJS (`node --check` إذا Node موجود على السيرفر) + أنماط ثغرات شائعة. إذا في مشكلة بيرجّعها للنموذج ليصلّحها (جولتين). بالتصحيح بيتأكد إنو ما انحذفت دوال/مسارات موجودة.
5. **مراجعة ذاتية** للمشاريع الطويلة فقط.
6. سطر **🔎 فحص Ryn code** بآخر الجواب بيقول بالضبط شو انفحص. **ما بنشغّل كود النموذج أبداً.**

متغيرات: `RYN_CODE_ENGINEER=0` (تعطيل كامل)، `RYN_CODE_REVIEW=0` (بدون مراجعة ذاتية)، `RYN_CODE_PIPELINE_SECONDS` (الميزانية الزمنية، الافتراضي 200). كل طلب عادي = نداء واحد؛ لو انلقت مشكلة 2–3؛ المشاريع الطويلة حتى 5 تقريباً.

#### دروس من تجربة حقيقية (تشرين الثاني 2026)

طلب "صحّح الأخطاء واكتشف ثغرات" على `server.js` رجّع 3 ملفات: باتش GitHub مقطوع (بدون REPLACE ولا إغلاق، ودمج إكمال مكسور)، ومقطع JS مكرر، وملف كامل مختصر (`// باقي الكود يبقى كما هو`) ناقصو 5 مسارات. صارت الفاحصات التالية تلقطها:

- **كود مختصر** بأي لغة (حتى بالعربي) ← إصلاح تلقائي، وإذا ضل بيتعلّم ⛔.
- **بوابة العقد لـ JS/Express:** إذا الملف الكامل ناقصو مسارات/دوال من الأصل.
- **مدقق باتش GitHub:** مسكّر، فيه SEARCH/====/REPLACE، SEARCH صغير ومطابق حرفياً للأصل.
- **دمج الإكمال** بيعالج القطع بنص السطر وبداية "...".
- **تبعيات جديدة** (مثل express-rate-limit) بتنذكر بالفوتر.
- لو بقي بالجواب مشكلة خطيرة، **وسوم `<github_patch/create/delete>` بتتعطّل تلقائياً** ما ينرفع شي مكسور على المستودع.

#### درس ثاني: "الحل" المزوّر (تشرين الثاني 2026)

لما `server.js` استورد `./middleware/auth` و`./services/ai` (مو موجودين بالمستودع)، Ryn code "حلّها" بدوال فاضية (`no-op`) وحالة AI وهمية وسرّ JWT افتراضي (`process.env.JWT_SECRET || 'default-secret-change-me'`) وقال إنو آمن، وفحصو الآلي كان بس "الصيغة سليمة: Bash" على `npm install`. الإضافات:

- **فاحص الستَبات** (`no-op`, `placeholder`, `stub`, `مؤقت`, ...) ← يعتبرها كود مختصر.
- **قاعدة السرّ الافتراضي** `secret-fallback` (JS وبايثون): المتغير الناقص لازم يرمي خطأ، مو يشتغل بسرّ معروف.
- **تطبيق الباتش افتراضياً** على ملفك الأصلي (إذا كان بالمحادثة): بيتأكد إنو بينطبق مرة وحدة، وصيغة الملف بعد التعديل سليمة، وما أدخل ثغرات جديدة، وما شال مسارات.
- وسوم `<github_create>` بتنفحص كملف كامل، وأجوبة الإصلاح بصيغة باتش بتنقبل.
- بلوكات الأوامر (`npm install`...) ما بتنحسب كود مسلَّم، وما بتطلع "✅" عليها.
- بروتوكول جديد: "ما بتدّعي إنو ملف مش موجود لمجرد إنك ما شفتو، وما بتزوّر وحدة ناقصة؛ قلّي شو ناقص واعرض خيارات حقيقية".

#### درس تالت: ملف جديد بباتش + أخطاء منطقية صامتة (تشرين الثاني 2026)

Ryn code ولّد `middleware/auth.js` و`services/ai.js` بصيغة SEARCH/REPLACE (وهي لتعديل نص موجود، مو لملف جديد)، وكود `chatRyn` فيو `const { model = '...' } = context` بيظلّل `model` العام فصارت الدالة بترجّع رسالة الخطأ دايماً (جرّبتها بـ node: `model.startChat is not a function`)، وما طابق طريقة استدعاء `server.js` (`chatRyn({...})` بكائن واحد)، و`expenses.sort()` بيعدّل مصفوفة الـ store بالمكان، والشرح ذكر `src/aiHelper.js` و`OPENAI_API_KEY` ما إلهم وجود. الفاحصات الجديدة:

- **ملف جديد بباتش:** SEARCH مو نص موجود (فيو تعليق باسم الملف / `module.exports` / 15+ سطر) ← "استعمل `<github_create>`". وSEARCH مطابق لـ REPLACE، ووسم `</github_patch>` زايد.
- **تظليل المتغيرات** (`js_shadow_issues`)، **تعديل المدخلات** `.sort()` (`js_mutation_issues`)، و**توافق الدالة مع المستدعي** عدد الوسائط وشكل الكائن (`call_contract_issues`) — بالمقارنة مع الملفات اللي شافها النموذج.
- **ادعاءات مخترعة بالشرح** (`unbacked_references`): ملفات/متغيرات بيئة مذكورة بالشرح وما إلها أثر بالكود ولا بالسياق.
- حدود: الفحص نمطي مو تنفيذ؛ بيلقط هالأصناف بس، وأخطاء منطق تانية بتحتاج اختبارات حقيقية.

#### الإصدار 8 (فوتر برقم النسخة)

- الفوتر صار بيظهر رقم النسخة: `🔎 فحص Ryn code (v8)`. إذا الفوتر بردّك ما فيو الرقم، السيرفر لسا شغّال بنسخة قديمة من `ryn_engineer.py` (تأكد من الرفع ومن نشر Render الجديد).
- فاحص الستَبات بيلقط "stubs" بالجمع ونصوص مثل `'chat stub'`.
- الثغرات الأمنية والأخطاء المنطقية كمان بتعطّل وسوم `<github_patch/create>` تلقائياً.
- لو الكود بيستورد وحدات محلية (`require('./x')`) ومصدرها مو بالمحادثة، النموذج بياخد تنبيه صريح: لا تخترع بدائل، قول إنها ناقصة واطلبها.

#### الإصدار 9: Ryn code "تلميذ" (نموذج قوي، أمثلة صح، حقائق، ورأي ثاني)

- **بوابة الجودة:** كل نموذج إله مستوى (`TIERS` بـ `ryn_code.py`: 1 قوي، 2 كويس، 3 صغير). طلبات **التصليح والفحص الأمني والمشاريع الطويلة** بتنحصر بالمستوى 1 و2 (`RYN_CODE_MAX_TIER_CRITICAL`، الافتراضي 2). إذا الأقوياء خلصوا حدّهم، بيجي جواب صادق ("استنى X دقيقة أو ضيف مفاتيح") بدل كود مزوّر من نموذج ضعيف. للسماح بالكل: `RYN_CODE_MAX_TIER_CRITICAL=3`.
- **أمثلة صح** (WORKED EXAMPLES) جوّا بروتوكول التصليح والأمان: وحدة ناقصة ← قول إنها ناقصة واطلبها؛ باتش صح؛ ما تقول "غير مستخدم" قبل ما تعدّ.
- **حقائق محسوبة بالأدوات** (VERIFIED FACTS): كم مرة انستعمل كل اسم مستورد، والوحدات المحلية اللي مصدرها مو بالمحادثة. بتنرسل للنموذج، وبنفحص إدعاءات "غير مستخدم" بعد الجواب.
- **رأي نموذج تاني:** إذا بعد جولتين إصلاح بقيت مشاكل، بنطلب جواب جديد من نموذج **مختلف** (`RYN_CODE_SECOND_OPINION=0` للتعطيل) وبنأخذه إذا كان أنضف.
- **جواب صادق بدل كود مزوّر:** إذا النموذج رد "الملفات ناقصة، ابعتهم" بعد ما كان طالع كود مزوّر، بنقبلو.
- رقم النسخة بالفوتر: `(v9)`.

#### الإصدار 10: المحرّك بيبني الباتش (`ryn_edits.py`)

أكتر شي كان بيفشل: النموذج ينسخ SEARCH غلط، أو يختار نص بيتكرر، أو ينسى علامة النهاية. هلق النموذج ما بينسخ شي. بيكتب:

```
<ryn_edit file="server.js" commit="وصف">
  <replace function="getJwtSecret"> ...الدالة الجديدة كاملة... </replace>
  <replace route="POST /api/auth/login"> ...المسار كامل... </replace>
  <replace lines="const app = express();" occurrence="1"> ... </replace>
  <insert_after function="verifyToken"> ... </insert_after>
  <insert_before lines="module.exports = app;"> ... </insert_before>
  <delete function="oldHelper"/>
</ryn_edit>
```

والمحرّك بيلاقي الهدف بالملف الأصلي (دوال/مسارات JS، دوال/كلاسات بايثون عبر `ast`، أو أسطر بغض النظر عن المسافات)، بيعدّل المسافات، بيبني SEARCH مطابق حرفياً وفريد (بيزيد سياق لو بيتكرر)، وبيتحقق بتطبيق الباتش تسلسلياً. الناتج بالجواب: `<github_patch>` + **diff** مقروء + **الملف كامل بعد التعديل** (إذا أقل من 600 سطر) لتقدر تستعملو يدوياً. إذا الهدف غلط أو بيتكرر، النموذج بياخد رسالة دقيقة ("الدوال الموجودة: ...", "بيتطابق بالأسطر 12 و340، حط occurrence") ويصلّح.

- الباتش المبني بيتطبّق افتراضياً على ملفك وبيتفحص (صيغة، ثغرات جديدة، مسارات انحذفت، سرّ افتراضي).
- الإكمال المقطوع صار بيطلب من النموذج يعيد آخر سطر كامل، والدمج بيستبدل الجزء الناقص.
- أجوبة `<github_patch>` اليدوية القديمة لسا بتنفحص بنفس المدقق.
- رقم النسخة بالفوتر: `(v10)`.

#### الإصدار 11: المحرّك بيشوف كل المحادثة

- **كان بيحلّل آخر رسالة بس.** لو الملف انبعت برسالة قبل ("هاد server.js") وبعدين "صحح الأخطاء"، ما كان يلاقي الملف ويرفض `<ryn_edit>`. هلق التحليل وبناء الباتشات بيشوفوا كل السجل، وبيفضّلوا **أحدث نسخة** من الملف. وطلب بسيط ("صحح") بعد رسالة فيها كود بيتصنّف مهمة كود، أما "شكراً" فلا.
- **إنذار JSX كاذب:** `Promise<Object>` بتعليق JSDoc كان يخلّي الفحص يتخطّى صيغة الملف. هلق بنشيل التعليقات وما منعتبر `Type<Generic>` JSX.
- **أمثلة سلبية** (`// BAD: stub`، "لا تفعل هيك") ما عاد بتنحسب كود مختصر.
- **وحدة محلية مخترعة:** `require('../utils/logger')` بكود الجواب وما إلو أثر بالمحادثة ولا انخلق ← `claims:` بيدخل جولة الإصلاح.
- الفوتر ما عاد يقول "ما فحصت صيغة: js" إذا كتل JS تانية انفحصت.
- ادعاء "غير مستخدم" بينعدّ بكل نسخة ملف لحالها (مو مجموع النسخ المكررة بالسجل).
- بروتوكول: إذا طلبت ملفات اسأل بإيجاز، وما تكتب كود بيخمّن محتواها.

#### الإصدار 12: حجم الإدخال والنماذج المتاحة فعلاً

- **أرقام الحجم (من الكود):** رفع واحد ≤ 30 ميغا (`MAX_UPLOAD`). مشروع zip: بيمسح لـ 5000 مدخل، بيرفض لو الحجم بعد الفك > 250 ميغا، بيتخطّى الثنائيات والملفات > 600 كيلو، بيقرا أول 600 ملف (الأهم أول: نقاط الدخول والإعدادات، والاختبارات والتوثيق آخر شي)، وسقف النص 2,500,000 حرف (`PROJECT_CAP`). الطلب الواحد ≤ 400,000 حرف، والسجل آخر 20 رسالة بميزانية 450,000 حرف.
- **السعة لكل نموذج** (`capacity_of` بـ `ryn_code.py`): Gemini ~2,000,000 حرف (نافذة 1,048,576 توكن). Groq: 24,000 حرف (سقف التطبيق `max_chars`، وغير هيك كان الطلب الأكبر ينقطع من النص بصمت). الباقي افتراضي متحفّظ 100,000 حرف (`RYN_CODE_CAPACITY_<KEY>` للتعديل). نموذج ما بيتحمّل حجم الطلب بيتخطّاه؛ إذا ما بتحمّلو ولا واحد بتجي رسالة صريحة بدل جواب مقطوع.
- **نماذج Gemini 4 Carbon/Argon/Neon مدفوعة فقط** (توثيق Google). مخفية افتراضياً؛ مفتاح مدفوع ← `RYN_CODE_GEMINI_PAID=1`. **Gemini 4 Hydrogen** عندو طبقة مجانية، فصار هو الأول بالمجاني (المستوى 1).
- **سقف التوكنات اليومي** (`TOKEN_LIMITS`): Groq GPT-OSS 120B وSambaNova 200K توكن/يوم؛ النموذج بينحظر لما يوصل لو بقي عدد طلبات.
- الإخراج: Gemini حتى 65,536 توكن بالرد؛ باقي المزودين 6000 توكن بالنداء مع إكمال تلقائي حتى 3 مرات. للملفات الكبيرة استعمل `<ryn_edit>` (بيرجّع الدوال المعدّلة بس).

#### الإصدار 13: الملفات الكبيرة (حوالي 7000 سطر)

قياس فعلي على ملف JS بـ 12,500 سطر (300 ألف حرف): فحص الصيغة بـ node سليم، الفحص الأمني فوري، وبناء باتش تعديل دالة وحدة بـ 0.05 ثانية والجواب أقل من 6000 حرف.

- `SCAN_LIMIT` (فحص الصيغة والأنماط) من 200 ألف لـ 1.5 مليون حرف (الفحص 520 ألف حرف بايثون = 1.3 ثانية)، وإذا الكود أكبر من هيك الفوتر بيقول "فحصت أول N حرف بس".
- سقف الرسالة الواحدة بالسجل بوضع Ryn code: 400 ألف حرف (كان 150 ألف) وميزانية السجل 600 ألف (كانت 450 ألف)، عشان ملف كبير انبعت برسالة سابقة يضل كامل لما تكتب "صحح". بالأوضاع التانية السقف القديم.
- ملاحظة: الرسائل المحفوظة بذاكرة المتصفح (localStorage) بتنقص لـ 40,000 حرف **بعد إعادة تحميل الصفحة**. بعد ما تعيد التحميل ابعت الملف من جديد.
- فوق 100 ألف حرف (~2500 سطر) ما بيقدر يقراه غير نماذج Gemini (سعتها 2 مليون حرف)؛ الباقي بيتخطّاهم المحرّك مو بيقطّع الملف.
