# Dress Redesign Agent — ניתוח מעמיק ורודמאפ פיתוח מבוסס מחקר

> **גרסה 4 — Phase 0 עוצב מחדש לפי 8 דרישות ספציפיות.**
> הרודמאפ מבוסס מחקר ומשקף ממצאים שנתמכים בראיות. כל הצעה מסומנת כ-confirmed/hypothesis/untested.

---

## 1. חזון המוצר — הבנה מחודשת לאחר המחקר

המוצר הוא מעצב אופנה אישי חכם לשינוי עיצוב שמלות. הבנת מה שמייחד אותו מכלי AI גנרי:

**תהליך עיצוב upcycling אמיתי הוא "materials-first"** — לא "concept-first". מעצבים מקצועיים שעובדים עם בגדים קיימים מתחילים מהגרמנט עצמו: כמה בד יש, איך הוא מתנהג, מה הפוטנציאל הצורני שלו. רק לאחר מכן מגיע הקונספט. הפורמולה הנוכחית (heritage silhouette + fabric + modern element) עובדת בכיוון ההפוך — היא מתחילה מהקונספט ואז מנסה להחיל אותו על הגרמנט. זה מסביר מדוע העיצובים עלולים להרגיש מורכבים מאלמנטים ולא מכוונים אמיתית.

**השאלה הנכונה לשאול**: לא "איזה heritage silhouette מתאים לסגנון הזה?" אלא "מה הפוטנציאל הייחודי של השמלה הזו, ואיזה עיצוב ינצל אותו בצורה הטובה ביותר?"

---

## 2. הארכיטקטורה הנוכחית (תיאור מדויק)

> **עודכן 2026-12-21 — Phase 2 checkpoint.** הארכיטקטורה שלהלן משקפת את הקוד בפועל.
> הארכיטקטורה המקורית (Phase 0 baseline) תועדה ב-`docs/DEVELOPMENT_ROADMAP.md` v1.

### Pipeline של 8 שלבים
```
app.py (Streamlit RTL Hebrew)
  → SequentialAgent (Google ADK 2.3.0)
      1. DressAnalyzerAgent       [gemini-3.5-flash-lite, multimodal vision, מאושר/מנוחש markers]
      2. TrendResearchAgent       [gemini-3.5-flash-lite, google_search, uses dress_analysis]
      3. DesignCreatorAgent       [gemini-2.5-flash, EXPLORATION block]
      4. DesignValidatorAgent     [gemini-2.5-flash, 8 checks]
      5. ImageGeneratorAgent      [gemini-3.5-flash-lite → generate_dress_sketch tool]
      6. SketchValidatorAgent     [gemini-3.5-flash-lite → validate_sketch tool]
      7. SeamstressGuideAgent     [gemini-3.5-flash-lite, alteration vs. construction distinction]
      8. SeamstressValidatorAgent [gemini-3.5-flash-lite → validate_seamstress_guide tool]

כלים:
  - generate_dress_sketch     → gemini-3.1-flash-image (hybrid image-to-image, DEFAULT)
  - validate_sketch           → gemini-2.5-flash (vision)
  - validate_seamstress_guide → gemini-2.5-flash

שכבת ולידציה דטרמיניסטית:
  - dress_agent/validation/plan_checks.py — 6 בדיקות Python לפני ה-LLM validator
```

### Session State עיקרי
`user_preferences`, `dress_analysis`, `trend_insights`, `design_concept`, `final_design_concept`, `sketch_path`, `seamstress_guide`, `generation_approach`, `generation_approach_used` + status flags.

---

## 3. נקודות חוזק קיימות — לשמר

- **ידע חייטות מקצועי עמוק** ב-SeamstressGuideAgent: 13 שלבים, grain direction, needle matching, edge finishing לפי בד
- **הבחנה מפורשת alteration vs. new construction** — Step 0 "הערכת הגרמנט הקיים" חובה לכל רמות השינוי
- **Change level constraints** (light/moderate/radical) — עקרון ששמלה המקורית היא הבסיס
- **DesignValidatorAgent** עם gemini-2.5-flash ו-8 בדיקות compliance + consistency
- **plan_checks.py** — ולידציה דטרמיניסטית של design_concept לפני ה-LLM
- **לולאות ולידציה** (3 ניסיונות ב-sketch + seamstress guide)
- **Safety mechanisms**: shadow seam warning, irreversible steps עם ⚠️
- **Multi-user safety** עם UUID per run
- **Image rendering specification** עם fabric-specific rendering rules
- **357 regression tests** (pytest, כולל fixtures מ-P1-03/P1-12)

---

## 4. ממצאים מחקר א׳: בחירת מודלים

### 4.1 ממצא קריטי: `gemini-flash-lite-latest` הוא moving alias

**מה שגילינו:** ה-alias `gemini-flash-lite-latest` כיום מנותב ל-Gemini 3.5 Flash-Lite — לא 2.5 Flash-Lite שבגינו תוכנן הפרויקט. מחיר Gemini 3.5 Flash-Lite הוא $0.30/$2.50 לעומת $0.10/$0.40 של 2.5 Flash-Lite — **פי 3 יקר יותר**. זהו סיכון תפעולי מיידי: העלות הנוכחית גבוהה ממה שנראה על פי הקוד.

**המלצה מיידית:** Pin to explicit version numbers — להחליף `gemini-flash-lite-latest` ב-`gemini-2.5-flash-lite` בכל הסוכנים שמשתמשים בו. זה לא שיפור איכות — זה תיקון בעיית עלות.

### 4.2 פער האיכות: Flash-Lite vs. Flash

**ממצאים מדידים** (LLM Stats benchmarks):

| מדד | Gemini 2.5 Flash | Gemini 2.5 Flash-Lite | הפרש |
|-----|-------------------|------------------------|------|
| Overall Score | 20.6 | 9.3 | **×2.2** |
| Reasoning | 20.3 | 9.8 | **×2.1** |
| Vision/Multimodal | 19.4 | 11.3 | **×1.7** |
| GPQA benchmark | 78.3% | 64.6% | **+13.7pp** |
| AIME 2025 | 78% | 49.8% | **+28.2pp** |

Flash-Lite תוכנן לעיבוד volume גבוה של משימות חד-ממדיות ופשוטות. DesignCreatorAgent (פרומפט 161 שורות, יצירתיות + היגיון טכני) ו-SeamstressGuideAgent (146 שורות, כללים מורכבים) הם בדיוק המשימות שבהן הפער הזה מורגש ביותר.

### 4.3 Gemini 2.5 Pro — האם כדאי?

**ממצא:** Pro עולה פי 4 מ-Flash ($1.25 vs $0.30 input, $10 vs $2.50 output). הפגיעה בבנצ'מרקים: +6 נקודות overall (26.6 vs 20.6). הפגיעה הגדולה ביותר היא ב-math/coding — לא רלוונטי לאופנה. **מסקנה:** Pro לא מוצדק כברירת מחדל. ייתכן שכדאי לשקול אותו לDesignCreatorAgent בלבד, בתנאי שיש תקציב.

### 4.4 מה עם מודלים מחוץ ל-Google?

**GPT-4o (OpenAI)** — $2.50/$10.00: התוצאות הטובות ביותר המתועדות לניתוח ויזואלי של בגדים מתמונה. מחקר (arXiv 2509.04705) מצא ~80% דיוק בזיהוי fabric construction. עדיף ל-DressAnalyzerAgent על פי מחקר, אבל מצריך יציאה מה-Google ecosystem.

**Claude Sonnet 5.5 (Anthropic)** — $2.00/$10.00: יכולת creative reasoning מצוינת. זול יותר מהמודלים Claude הישנים שבהם דנו. מתאים ל-DesignCreatorAgent. מצריך יציאה מה-ecosystem.

**מסקנה:** Cross-provider setup מורכב יותר לתחזוקה ויצריך שינויים ב-ADK setup. ההמלצה היא להישאר ב-Google ecosystem לפחות בשלב הראשון, ולהעלות ל-Flash. Cross-provider יישקל רק אם Flash לא מספיק.

### 4.5 מודלי Image Generation

| מודל | עלות/תמונה | API | הערות |
|------|------------|-----|-------|
| `gemini-3.1-flash-image` | ~$0.034 | ✅ | נוכחי; תומך image-to-image |
| `gemini-3-pro-image` | ~$0.134 | ✅ | Premium; Google ecosystem |
| FLUX 1.1 Pro | ~$0.040 | ✅ Replicate/fal.ai | הטוב ביותר ל-API-accessible illustration |
| Imagen 4 | $0.020-0.040 | ✅ Vertex AI | Alternative Google option |
| Midjourney v7 | — | ❌ | הכי טוב לאיכות אבל אין API |
| GPT-image-1 | $0.006-0.211 | ✅ | Strong prompt adherence, supports editing |

**ממצא חשוב:** image generation מהווה 55-85% מעלות כל pipeline run (~$0.034). שיפורי מודלי text הם בעלי ROI נמוך יחסית בהיבט עלות.

### 4.6 ניתוח עלות מלאה לריצה

| Configuration | עלות/ריצה |
|--------------|-----------|
| נוכחי (aliases לא pinned, עלול להיות גבוה) | ~$0.040+ |
| Pinned ל-2.5 Flash-Lite + נוכחי | ~$0.040 |
| Upgrade ל-Gemini 2.5 Flash לכולם | ~$0.063 |
| Cross-provider premium (GPT-4o + Claude + Flux) | ~$0.096 |

---

## 5. ממצאים מחקר ב׳: אינטליגנציה אופנתית ויצירתיות

### 5.1 הבעיה הבסיסית עם הגישה הנוכחית

**ממצא מחקר (163 מחקרים):** מערכות AI rule-based "הן משקיפות אנליטיות ולא יוצרות — מייצרות ממוצעים סטטיסטיים של קטגוריות סגנון, לא עיצוב אמיתי." הנוסחה הנוכחית (heritage + fabric + modern element) היא בדיוק ה-"statistical midpoint" שהמחקר מזהה כחולשה מרכזית.

הבעיות הספציפיות שתועדו ב-AI fashion systems:
- מודלים "לא יודעים שלדנים יש strength אחרת מחיפון" — טיפול בבדים כמשטח צבועים ולא כחומרים פיזיים
- יצירת בגדים "שמחסירים darts, plackets, ו-buttonholes הנחוצים ללבישה פיזית"
- חוסר יכולת להגיב ל-"צמצם את הניל ב-2 ס"מ" באופן עקבי
- "print alignment fails" — אלגוריתמים שמייצרים צורות יפות אבל לא מייצרים בגדים

### 5.2 גישות מוכחות לשיפור creative reasoning

**א. Chain-of-Thought במקום כללים hardcoded**

**ראיות:** מחקר arXiv 2407.14944 מדד ישירות: CoT "results in a variety of colors and textures, enhancing the diversity of outputs." מדידה עם CLIPscore + human evaluation.

**מה זה אומר בפועל:** במקום `"glam MUST have light-catching fabric. No exceptions."` — נשאל את המודל:
```
Analyze the existing garment's fabric properties: drape, structure, weight.
Given target style [X], what PHYSICAL PROPERTIES (not fabric names) would create
the intended silhouette? What material would deliver those properties while
working with the existing construction? Explain your reasoning.
```
זה מייצר החלטות בד מבוססות היגיון ולא template. עלות: אפס תשתית נוספת.

**ב. Concept Competition — 3 קונספטים, בחר האחד הטוב ביותר**

**ראיות מדידות:** Microsoft Research (arXiv 2605.17885) — מערכות multi-agent עם Creative Competition עקפו צוותי אדם (Cohen's d=1.50). "top-performing LLM idea exceeded top human idea by 58%." ה-advantage הגדול ביותר הוא ב-upper tail — יצירת מספר קונספטים ובחירת הטוב ביותר מנצלת את היתרון הזה.

**מה זה אומר בפועל:** DesignCreatorAgent מייצר 3 קונספטים שונים (conservative/recommended/bold direction). DesignValidatorAgent בוחר ומנמק את הבחירה. המשתמש יכול לראות את שלושתם.

**ג. Critique-Revise Loop**

**ראיות מדידות:** iterative refinement הוסיף +45.3% ל-creative quality של GPT-4.1 (arXiv 2605.17885). The mechanism: "efficient exploration with high semantic spread."

**מה זה אומר בפועל:** Generate concept → "Creative Director" agent מעריך נגד קריטריונים ספציפיים → revise. לא עוד ולידציה של compliance — הערכת quality אמיתית.

**ד. הפרדה: Creative Director vs. Technical Feasibility**

**ממצא מחקר:** "separation of generative (Explore mode) from evaluative (Focus mode) agents improves both creativity and quality." ה-Creative Director מייצר ללא מגבלות; ה-Technical Director בודק feasibility. מונע מה-Creative Agent להיות מוגבל על ידי חשיבה טכנית בזמן הרעיון.

**ה. Multi-Agent Design Jury עם personas שונים**

**ראיות:** MultiColleagues (arXiv 2510.23904) — topic branching 6.45 vs. 3.50 (p<0.001), creative exploration 6.00 vs. 4.95 (p=0.018). Dynamic ranking שבוחר "next speaker" על בסיס contextual relevance.

**למשל:** 5 personas — Minimalist, Maximalist, Heritage/Artisan, Structural/Technical, Contemporary/Trend — כל אחד מציע כיוון. Facilitator agent מסנתז.

### 5.3 Fashion Knowledge — מה קיים ומה לא

**מה שקיים ומוכן לשימוש:**
- **FashionEcoKG** (arXiv 2608.22688): knowledge graph עם 7,299 entities, 10,592 triples. מייצג ידע אופנה מאוחד. מחקר בלבד, לא API, אבל גישה replicable.
- **Marqo-FashionCLIP**: embedding model לחיפוש visual similarity. +22% על FashionCLIP2.0. זמין כ-open model לחיפוש reference images.
- **FashionKG-RAG**: RAG על knowledge graph — +7-10 percentage points ב-fashion QA accuracy vs. no-RAG.

**ממצא קריטי — Naive Text RAG פוגע:**
מחקר FashionKG-RAG מדד ישירות: text RAG (unstructured) **הוריד** ביצועים ב-5-7%. Knowledge graph structured retrieval **הרים** אותם ב-7-10pp. מסקנה: RAG כן — אבל רק מתוך knowledge graph מובנה, לא מחיפוש טקסט חופשי.

**מה שלא קיים:**
- אין database מוכן ונגיש לתכונות פיזיות של בדים (GSM, drape coefficient, hand, stretch, recovery) בפורמט AI-ready
- אין production API לאופנה (WGSN — enterprise, $15k-50k/year; Vogue Archive — institutional)
- אין מודל AI ייעודי לאופנה שזמין כ-API production

### 5.4 תהליך עיצוב upcycling מקצועי — מה צריך לשנות

מחקר "Material Inventories and Garment Ontologies" מתאר 3 טכניקות שמעצבי upcycling מקצועיים משתמשים בהן:
1. **Garment Biographies** — ניסוי פיזי עם הגרמנט להבנת הפוטנציאל הצורני
2. **Garment Topologies** — סידור על הרצפה להבנת צורה תלת-ממדית
3. **Garment Geographies** — שימוש בקווים ומסגרות לחקר קומפוזיציה

ה-AI שלנו לא יכול לעשות פיזית את הדברים האלה, אבל יכול לחקות את השאלות שהמעצב שואל. ב-DressAnalyzerAgent: לא רק "מה יש כאן?" אלא גם "מה הפוטנציאל הצורני של הגרמנט הזה?" ב-DesignCreatorAgent: "אילו אלמנטים קיימים (hem, pockets, plackets, buttons, construction lines) הם assets לעיצוב, לא רק properties לתיעוד?"

---

## 6. ממצאים מחקר ג׳: Image Generation ושימור הגרמנט

### 6.1 ממצא מרכזי: Image-to-Image זמין עכשיו

**`gemini-3.1-flash-image` תומך ב-image-to-image editing כבר עכשיו** דרך Interactions API. זה לא long-term opportunity — זה available today.

```python
interaction = client.interactions.create(
    model="gemini-3.1-flash-image",
    input=[
        {"type": "text", "text": "Redesign this dress: change neckline to V-neck, replace sequins with velvet, keep A-line silhouette. Fashion illustration style."},
        {"type": "image", "data": base64.b64encode(image_bytes).decode("utf-8"), "mime_type": "image/jpeg"},
    ],
)
```

### 6.2 Multi-turn Chaining לעקביות Front/Back

הבעיה הנוכחית: front view ו-back view נוצרים בנפרד — אין ערובה לעקביות ויזואלית. הפתרון:

```python
# Front view — first call
front_interaction = client.interactions.create(model="gemini-3.1-flash-image", input=[...])

# Back view — chained to front
back_interaction = client.interactions.create(
    model="gemini-3.1-flash-image",
    previous_interaction_id=front_interaction.id,  # preserves visual context
    input=[{"type": "text", "text": "Now draw the back view of the same dress."}],
)
```

ה-`previous_interaction_id` שומר על אותו proportions, fabric textures, ו-design elements בין ה-views. זה פותר את בעיית ה-inconsistency בין front ו-back.

### 6.3 עד 14 Reference Images

ניתן להעביר עד 14 תמונות reference בו-זמנית. פוטנציאל:
- תמונת השמלה המקורית
- תמונות reference לסגנון (style board)
- דוגמאות לבד המוצע
- reference לsilhouette

### 6.4 גישות אלטרנטיביות — השוואה

| גישה | שימור גרמנט | איכות illustration | מורכבות | הערות |
|------|-------------|-------------------|---------|-------|
| **Text-to-image (נוכחי)** | ❌ אפס | בינונית | נמוכה | מייצר "שמלה חדשה" לא "שמלה שונה" |
| **Image-to-image (Gemini)** | ✅ טוב | בינונית-טובה | נמוכה (same API) | **המלצה מיידית** |
| **GPT-image-1 editing** | ✅ טוב | טובה מאוד | בינונית (new provider) | Mask-based inpainting, strong illustration |
| **FashionTailor/IP-Adapter** | ✅ מצוין | ✅ מצוין | גבוהה מאוד | research-grade, complex engineering |
| **FLUX.1 Kontext** | ✅ טוב | ✅ טוב | בינונית | $0.04/image, API-accessible |

### 6.5 שאלה: front+back נפרד vs. side-by-side

**הפרדה לשתי קריאות נפרדות** (עם chaining) מייצרת:
- כל view גדול ומפורט יותר
- עקביות ויזואלית (via `previous_interaction_id`)
- יותר גמישות לvalidation

**Side-by-side (נוכחי)** מייצר:
- תמונה אחת — פשוט להצגה
- כל view קטן יחצי
- risk של inconsistency

**המלצה:** עבור לשתי תמונות נפרדות עם chaining. הצגת שתי התמונות ב-UI אינה מורכבת.

---

## 7. ממצאים מחקר ד׳: Structured Communication ב-ADK

### 7.1 `output_schema` — תמיכה עקרונית, בעיות ידועות

**מה שנמצא ב-ADK 2.3.0:**
- `output_schema` הוא parameter ראשוני ב-`LlmAgent` — מקבל Pydantic `BaseModel`
- כאשר מוגדר עם `output_key`, ה-JSON המאומת נכתב אוטומטית ל-state
- **אבל:** GitHub issues פתוחות: #3413, #3969 — "output_schema + tools causes infinite loop" ו-"output_schema ignored when tools present"
- ADK 2.3.0 release notes לא מזכיר תיקון של הבעיות האלה

### 7.2 המלצת ADK team: Split-Agent Pattern

```
Agent A (tool-calling): has tools, NO output_schema → free text
         ↓ (via output_key)
Agent B (formatter):    NO tools, output_schema=DressAnalysis → structured JSON
```

זה ה-workaround המומלץ ע"י ה-ADK team עצמו.

### 7.3 פתרון אלגנטי: Embedded Dual-Output

```python
class DressAnalysis(BaseModel):
    fabric: str = Field(description="Primary fabric material (inferred from visual)")
    fabric_certainty: str = Field(description="certain/inferred/uncertain")
    neckline: str = Field(description="Neckline style with English fashion term")
    neckline_en: str = Field(description="Standard English fashion term only")
    silhouette: str = Field(description="Overall silhouette shape")
    color: str = Field(description="Primary color(s)")
    sleeves: str = Field(description="Sleeve type and length")
    length: str = Field(description="Garment length")
    visible_construction: str = Field(description="Construction details visible in photo")
    invisible_unknowns: str = Field(description="Properties cannot be verified from photo alone")
    design_potential: str = Field(description="Unique design assets of this specific garment")
    description_hebrew: str = Field(description="Full natural language analysis in Hebrew for user display")
```

**field `description_hebrew`** מכיל את הטקסט העברי למשתמש. **שאר ה-fields** נגישים לסוכנים במבנה מדויק. פתרון אחד — שתי מטרות.

### 7.4 `gemini-3.1-flash-image` ו-structured outputs

**ממצא:** `gemini-3.1-flash-image` **לא תומך** ב-structured outputs, function calling, ו-code execution (מתועד בGoogle model card). ImageGeneratorAgent לא יכול להשתמש ב-`output_schema`. זה constraint ידוע.

### 7.5 ה-regex הבעייתי — פתרון מוצע

הקוד הנוכחי ב-`validate_sketch_tool.py`:
```python
r"IMAGE_PROMPT[:\s]+(.*?)(?=\n[A-Z][A-Z]|\Z)"
```
פגיע לשינויים בפורמט. עם structured output מ-DesignCreatorAgent, IMAGE_PROMPT יהיה field מוגדר — לא צריך regex בכלל. זו הסיבה האמיתית לשדרג ל-structured outputs: לא רק "cleanness" אלא ביטול מנגנוני parsing שבירים.

---

## 8. ממצאים מחקר ה׳: הערכת איכות אופנה

### 8.1 מה DesignValidatorAgent בודק (ולא בודק)

**מה הוא בודק (עובד היטב):**
- CHECK 1: Compliance עם change level
- CHECK 2: Structural feasibility (geometry)
- CHECK 3: Sewing achievability (fabric-technique compatibility)
- CHECK 4: Form compliance (preferences fulfilled)
- CHECK 5: IMAGE_PROMPT consistency (front/back)
- CHECK 6: Cross-section coherence

**מה שחסר לחלוטין — אין אפילו אזכור:**
- האם זה עיצוב טוב?
- האם יש focal point ברור?
- האם היחסים (proportions) עובדים?
- האם זה מרגיש כמו עיצוב אחד מכוון או חלקים שהורכבו?
- האם האלמנט ה"מיוחד" הוא באמת מיוחד?
- האם הפשטות (כשנדרשת) עובדת?

### 8.2 "Fashion Insider" כמדד לא מדיד

הפרומפט של DesignCreatorAgent (שורות 13-15) מגדיר:
> "Every woman who wears this... should look like a fashion insider — someone with taste and a point of view."

זה **aspirational standard שלא ניתן לבדוק ב-DesignValidatorAgent**. ה-validator לא שואל "האם זה עיצוב של fashion insider?" הוא שואל "האם זה עקבי ואפשרי?" — שאלות שונות לחלוטין.

### 8.3 ארבעה סוגי הערכה — לא אחד

| סוג | שאלה | DesignValidator (נוכחי) | נדרש |
|-----|------|------------------------|------|
| **Compliance** | האם מכבד העדפות המשתמש? | ✅ CHECK 4 | — |
| **Feasibility** | האם ניתן לתפור? | ✅ CHECKS 2,3 | — |
| **Consistency** | האם כל החלקים מסכימים? | ✅ CHECKS 1,5,6 | — |
| **Aesthetic Quality** | האם זה עיצוב טוב? | ❌ חסר | 🆕 |

**הסכנה בלי Aesthetic Quality Check:** עיצוב שעובר את כל 6 הבדיקות הנוכחיות יכול להיות:
- Generic ומשעמם (חולצה א-ליין עם תחרה)
- Over-decorated (5 elements שמתחרים)
- Incoherent (ריקמה boho + silhouette glam)
- Without a focal point
- Non-proportional for the stated age/body

### 8.4 הצעה לAesthetic Quality Check

**לא "הוסף detail ייחודי"** (זה עלול לעודד over-decoration). במקום זאת, בדוק:

```
AESTHETIC QUALITY CHECK:
1. FOCAL POINT: What is the single most dominant visual element?
   If there is no clear answer, or if more than 2 elements compete → flag
   
2. PROPORTION LOGIC: Does the skirt length create a balanced proportion with 
   the top design? (Examples: midi + unchanged top = "matronly" risk. 
   Short bodice detail + long skirt = focal point too high.)
   
3. EDIT DISCIPLINE: Count total design "moments" (embellishments + structural changes):
   - Minimalist: 0-1 moments (more → violates style)
   - Classic/Boho: 1-2 moments (3+ = over-designed)
   - Glam/Vintage: 2-3 moments (1 = under-designed for the style)
   
4. DISTINCTIVENESS TEST: Is the combination of elements genuinely unexpected, 
   or would this design appear on 20+ items in a mid-range fashion search?
   If the latter → flag and explain what ONE change would create distinction
   
5. MATERIAL-CONCEPT COHERENCE: Does the fabric FEEL RIGHT for the stated concept, 
   not just technically compatible? Ask: would you immediately identify the style 
   if you saw only the fabric?
```

זה מדיד, לא subjective, ומבוסס על עקרונות אמיתיים של עיצוב אופנה מקצועי.

---

## 9. ממצאים מחקר ו׳: תקפות ידע חייטות מקצועי

### 9.1 הבעיה המהותית: תרחיש לא נכון

**ממצא קריטי:** הרצף של 13 שלבי בנייה ב-SeamstressGuideAgent תוכנן לבניית בגד חדש מאפס — לא לאלטרציה של בגד קיים. זהו mismatch יסודי עם מטרת המוצר.

**הרצף הנוכחי:**
```
Pre-shrink → Interface → Stay-stitch → Darts → Style lines → 
Pockets → Zipper → Shoulder seams → Neckline → Side seams → 
Waist → Sleeves → Hem
```

**הבעיה:** "Pre-shrink all new fabric before cutting" — נכון. "Interface all areas BEFORE cutting" — נכון לבגד חדש. אבל הבגד הקיים **כבר תפור**. לא מפרקים אותו ובונים מחדש (חוץ מ-"radical" change). הרצף הנוכחי מניח deconstruction שרוב העיצובים לא דורשים.

### 9.2 מה ניתן ומה לא ניתן לאמת מתמונה

**ניתן לאמת (reliable):**
- סוג ניל, צורה, עומק
- אורך ושרוולים
- סגנון כללי וסיילואט
- צבע ופטרן
- נעילה גלויה (רוכסן גלוי, כפתורים)
- קישוטים גלויים (תחרה, ריקמה)

**לא ניתן לאמת מתמונה (inferred, unreliable):**
- תוכן סיבי בד (פוליאסטר ומשי נראים דומה)
- משקל ממשי (GSM) ו-hand
- נוכחות ו-type של lining
- נוכחות interfacing
- כיוון grain של הפיסות המקוריות
- איכות ומבנה תפירות פנימיות
- נוכחות boning או stabilizers

**הסכנה:** SeamstressGuideAgent מקבל `dress_analysis` מ-DressAnalyzerAgent שמבצע "infer from texture, drape, sheen" — ואז כותב הוראות חייטות **כאילו הוא יודע את הבד בוודאות**. חייטת שמקבלת הוראות "השתמשי ב-Microtex 60/8 לכל תפירה" ומגלה שהשמלה היא פוליאסטר כבד ולא חיפון — ה-AI יצר ביטחון שגוי.

### 9.3 בעיות תקפות ספציפיות

| כלל | קובץ | שורות | הערה |
|-----|------|-------|------|
| "Ruffles MUST be crosswise grain" | seamstress_guide.py | 33 | Overstated — bias is also valid, different drape |
| Shadow seam threshold: 5mm | seamstress_guide.py | 67 | Inconsistent with validator: 3mm |
| Construction sequence assumes new garment | seamstress_guide.py | 43-56 | Critical mismatch for alteration |
| No coverage of invisible zippers | seamstress_guide.py | — | Different insertion method entirely |
| No guidance for pre-existing alterations | seamstress_guide.py | — | Critical missing context |
| "French seam MANDATORY for chiffon" | seamstress_guide.py | 94 | Too strong — rolled hem is valid too |
| All properties stated as known fact | dress_analyzer.py+seamstress_guide.py | — | High-certainty language for inferred data |

### 9.4 מה צריך להשתנות

1. **הוסף uncertainty markers** ל-DressAnalyzerAgent: `fabric_certainty: "certain/inferred/uncertain"` (נכלל בPydantic model המוצע)
2. **הוסף `invisible_unknowns` field** — מה לא ניתן לראות ודורש בדיקה פיזית
3. **שנה את SeamstressGuideAgent** לעבוד ברצף alteration ולא new construction: "Before any cutting, check if [element] needs to be removed first" במקום "Start with pre-shrink"
4. **תקן אי-עקביות 5mm vs 3mm** בין seamstress_guide.py ו-validate_seamstress_tool.py
5. **הוסף disclaimer** ל-output: "הערות אלה מבוססות על ניתוח ויזואלי בלבד. בדקי פיזית את הבד והמבנה לפני ביצוע שלבים בלתי הפיכים."

---

## 10. ממצאים נוספים שלא היו בניתוח הראשוני

### 10.1 DressAnalyzerAgent חסר "Design Potential Assessment"

**מה חסר:** DressAnalyzerAgent מנתח "מה יש" אבל לא "מה אפשרי". מחקר upcycling מדגיש שמעצבים מקצועיים שואלים: "מה הפוטנציאל הצורני של הגרמנט הזה?" אלמנטים קיימים (חגורת מותן מעוצבת, כיסים ייחודיים, תפרים גלויים, כפתורים מיוחדים) הם assets לעיצוב — לא רק "construction details" לתיעוד.

**הוספה מוצעת ל-DressAnalysis schema:** field `design_potential` — "What specific design assets does this garment have that a redesign should leverage?" זה מחבר ישירות לDesignCreatorAgent שצריך לשאול "מה ייחודי בשמלה הזו?"

### 10.2 TrendResearchAgent — סדר ותפקיד לא אופטימליים

**בעיית רצף:** TrendResearchAgent רץ לפני DressAnalyzerAgent. כלומר: המחקר מתבצע מבלי לדעת מה השמלה. מעצב אמיתי קודם בוחן את הגרמנט, ואז חוקר: "מה עובד לשמלה מסוג זה? מה עשו עם שמלות A-line כותנה? איזה בדים מתאימים לשכבה על כותנה?" הסדר הנוכחי מייצר מחקר גנרי לסגנון, לא מחקר ייעודי לגרמנט.

**בעיית עומק:** 4 Google searches עם queries מוגדרים מראש מייצרים תשובות לשאלות שהמפתחים ניסחו — לא את השאלות שמעצב היה שואל. query ישראלי גנרי "Israel fashion dress {current_year}" מחזיר תוצאות גלובליות עם "Israel" בהן במקום תוכן ישראלי מקצועי.

**מה TrendResearchAgent יכול להיות:** מחקר השראה ורלוונטיות — לא רק trend forecasting. זה כולל: runway references לשמלות דומות, מה עשו מעצבים ספציפיים עם גרמנטים מסוג זה, חדשנות חומרים רלוונטית, references ויזואליים לסגנון. זה דורש שינוי בסדר הpipeline ובתפקיד הסוכן.

### 10.3 DesignValidatorAgent — "Radical" Fix חלש

כאשר עיצוב "radical" הוא בעצם קל, הfix המוצע הוא "add a bolder structural change" — אבל זה לא מגדיר מה "bolder structural change" אומר. DesignCreatorAgent כבר יצר עיצוב — ה-validator אמור להוסיף משהו חדש? זה עלול לשבור את עקרון "only fix what's objectively wrong."

### 10.4 SketchValidatorAgent — Validation Criteria לא מוגדרים

ה-validate_sketch tool שואל Gemini Vision "List only elements clearly missing or visually wrong" — אבל "wrong" לפי מה? אין rubric. למודל אין guidance: האם "slightly wrong shade of blue" הוא error? האם "neckline is deeper than described" הוא error? התוצאה: validation שתלויה לחלוטין בשיקול דעתו של המודל ללא anchor.

---

## 11. רודמאפ פיתוח מעודכן ומבוסס ראיות

### הבחנות חשובות לפני הרודמאפ

**בעיות מאומתות** (נתמכות בראיות ישירות):
- `gemini-flash-lite-latest` routing למודל יקר יותר
- Flash vs Flash-Lite quality gap (measured benchmarks)
- Image-to-image זמין עכשיו (confirmed API docs)
- output_schema + tools bugs (confirmed GitHub issues)
- Construction sequence mismatch (analysis-based finding)
- Shadow seam inconsistency 5mm vs 3mm (direct code reading)
- No aesthetic quality check (direct code reading)

**השערות שדורשות אימות** (supported but untested on this system):
- Multi-agent concept competition יוסיף איכות (proven in research, untested here)
- CWoT יעדיף hardcoded rules (proven in research, untested on fashion prompts)
- Gemini image-to-image תוצאות טובות יותר מtext-only (confirmed API capability, unconfirmed quality for fashion illustration)
- Structured outputs יוסיפו stability (confirmed workaround exists, unconfirmed integration effort)

**החלטות מוצר שדורשות דיון:**
- האם להציג 3 קונספטים למשתמש?
- האם להוסיף human-in-the-loop checkpoint?
- האם לצאת מה-Google ecosystem לחלק מהסוכנים?
- מה budget/run מקובל?

---

### שלב 0 — Baseline Capture (עדיפות: מיידית, לפני כל שינוי)

**כלל מחייב:** Phase 0 לא משנה שום דבר בקוד. לא גרסאות מודל, לא פרומפטים, לא סדר ה-pipeline, לא validation rules, לא התנהגות image generation. תפקידו לתעד את המצב הנוכחי בלבד.

**0.1 System snapshot** — model aliases, prompt hashes, known bugs (תיעוד בלבד — לא תיקון).

**0.2 Dataset** — 7 dev cases + 3 holdout. תמונות גרמנטים אמיתיות + מה ניתן לאמת ומה לא.

**0.3 Evaluation infrastructure** — Rubric + replay scripts. שמירת outputs לפני/אחרי כל validation attempt.

**0.4 Human evaluation** — 7 dev cases מוערכים לפי rubric מלא.

**קריטריון הצלחה:** Baseline מתועד ו-scored. ראה Section 15 לפרטים. זמן: 2-4 ימים.

---

**באגים ידועים שתועדו ב-Phase 0 ולא תוקנו:**
- `gemini-flash-lite-latest` — routing לא ידוע (עלות ואיכות בפועל לא ידועות) → תיקון ב-Phase 1
- Shadow seam threshold: 5mm ב-seamstress_guide.py vs. 3mm ב-validate_seamstress_tool.py → תיקון ב-Phase 1

---

### שלב 1 — שיפורים בעלי ROI גבוה (עדיפות: גבוהה)

**1.1 שדרוג מודלים** (complexity: נמוכה, impact: גבוהה)

| סוכן | נוכחי → מוצע | נימוק |
|------|-------------|-------|
| DressAnalyzerAgent | flash-lite → 2.5-flash | ניתוח ויזואלי = הבסיס של הכל; flash 1.7x בenchmark vision |
| DesignCreatorAgent | flash-lite → 2.5-flash | הלב היצירתי; 161 שורות; flash 2.1x בreasoning |
| SeamstressGuideAgent | flash-lite → 2.5-flash | 146 שורות כללים מורכבים; flash מוסיף reliability |

**SketchValidatorAgent ו-SeamstressValidatorAgent** — dispatcher בלבד. שדרוג שלהם לא ישפיע. הכלים שלהם כבר משתמשים ב-2.5-flash.

**עלות נוספת:** ~$0.023/run (מ-$0.040 ל-$0.063). שולית לעומת image generation cost.

**קריטריון הצלחה:** Fashion quality score עלה (human eval) ב-10+ runs לאחר שינוי vs. baseline.

---

**1.2 Image-to-Image Generation** (complexity: נמוכה-בינונית, impact: גבוהה מאוד)

**מדוע עכשיו ולא long-term:** שמירת הגרמנט המקורי היא core value proposition. זה available NOW ב-API הקיים.

**השינוי:** ב-`imagen_tool.py` — עדכן `generate_dress_sketch` לשלוח:
1. תמונת השמלה המקורית (מה-state)
2. IMAGE_PROMPT כהוראות שינוי
3. בקשה לshare visual context ב-call שני (back view) via `previous_interaction_id`

**פרמטר חדש ל-state:** `original_dress_image_bytes` — נוסף ב-app.py initialization.

**שאלה שדורשת ניסוי:** האם Gemini image-to-image מייצר fashion illustration style או photorealistic? יש לבחון. אם photorealistic — להוסיף "fashion croquis illustration style" לprompt.

**קריטריון הצלחה:** ב-human evaluation — sketch accuracy vs. original dress (unchanged elements preserved) עולה ב-+1 point (1-5 scale).

---

**1.3 Uncertainty Markers ב-DressAnalyzerAgent** (complexity: נמוכה, impact: בינונית)

**ב-dress_analyzer.py:** הוסף הוראה: "For each property, distinguish between CERTAIN (clearly visible), INFERRED (reasonable conclusion from visual), and UNCERTAIN (cannot determine from photo)."

**קריטריון הצלחה:** SeamstressGuideAgent מפסיקה לציין תכונות inferred כ-facts. כולל `invisible_unknowns` ב-output.

---

### שלב 2 — שיפורים ארכיטקטוניים (עדיפות: בינונית)

**2.1 Structured Output ל-DressAnalyzerAgent** (complexity: בינונית)

**מה:** Pydantic model עם embedded `description_hebrew` field. Split-agent pattern (tool-calling agent → formatter agent) כ-workaround לbug של output_schema + tools.

**למה עכשיו:** מסיר את ה-regex fragility ב-validate_sketch_tool.py ומאפשר לDesignCreatorAgent לקרוא fields ספציפיים ב-ודאות. תנאי לשיפורים עתידיים.

**ניסוי נדרש:** לאמת שhidden bug לא מתגלה. הtest suite הקיים יסייע.

---

**2.2 Design Potential Assessment** (complexity: נמוכה, impact: בינונית-גבוהה)

**ב-dress_analyzer.py:** הוסף שאלה: "What unique design assets does this garment have? List construction details, decorative elements, or structural features that a redesign could leverage rather than eliminate."

**ב-design_creator.py:** הוסף הוראה בתחילה: "First, identify which unique assets of this specific garment the redesign should LEVERAGE, not just preserve."

---

**2.3 Aesthetic Quality Check (CHECK 7) — גישה מבוססת עקרונות, לא כללים** (complexity: נמוכה, impact: גבוהה)

**הבעיה עם גרסה קודמת:** ספירת "design moments" לפי קטגוריית סגנון היא עצמה כלל rigid — שמלה glam עמוסה ומכוונת עדיפה על שמלה glam מינימלית רק כי "glam מותרות 2-3 moments." גישה זו מחליפה כלל אחד בכלל אחר.

**גישה עקרונות-מבוססת:**

```
CHECK 7 — Aesthetic intentionality (not compliance):

Evaluate each element in the design by asking:
"WHY is this element here, specifically in response to THIS dress and THIS person?"

For each design element:
- Is it responding to a specific quality of the original garment? (yes/no + explain)
- Is it responding to the user's stated preferences, occasion, or age? (yes/no + explain)
- If removed, would the design be incomplete or just simpler? (incomplete = intentional)

If an element cannot answer "yes" to at least one question above → flag as potentially gratuitous.

Also check:
- VISUAL HIERARCHY: Is there a clear primary focal point that the eye goes to first?
  If nothing reads as primary, or if everything competes equally → flag.
- PROPORTION DIALOGUE: Does the modified element create a conversation with the 
  unchanged elements? Or does it feel imposed onto a different dress?
- COHERENCE: Would a person describe this as "one idea" or "several ideas combined"?
```

**מה זה לא בודק:** מספר elements, מורכבות, רמת decoration. פשטות מכוונת ועיצוב מורכב מכוון שניהם תקינים — השאלה היא intentionality.

**קריטריון הצלחה:** לאחר baseline, human evaluators יסווגו designs לפי "feels intentional vs. assembled" — נבדוק אם CHECK 7 מנבא את הסיווג הזה.

---

**2.4 Concept Exploration: פנימי בשלב ראשון** (complexity: בינונית, impact: גבוהה)

**ראיות:** +58% above human maximum creativity (Microsoft Research, arXiv 2605.17885) — multi-agent creative exploration. הממצא הוא על internal diversity, לא בהכרח על הצגה למשתמש.

**גישה מוצעת (without UI changes):**

שלב א׳ — Internal exploration: DesignCreatorAgent מייצר 3 כיוונים שונים בתוך אותה קריאה, מנמק כל אחד, ואז בוחר את הטוב ביותר ומסביר למה. Output: רק הנבחר. המשתמש לא רואה את הדחויים.

```
Generate three distinct design concepts for this dress and person.
Concept A: leverages the most distinctive existing construction detail
Concept B: focuses on the most impactful change to the silhouette
Concept C: creates the strongest material contrast with the original

For each: explain what specific quality of this garment drives this direction.
Then select the strongest concept and explain your choice. Output only the selected concept.
```

שלב ב׳ (לאחר ניסוי) — אם הפנימי מוצלח, שקול: Progressive disclosure — "try a different direction" button שמאחזר קונספט דחוי מה-state. לא שינוי ל-3 tabs.

**ניסוי מוגדר:** הרץ 10 test cases עם ו-ללא הוראת internal exploration. Human eval: האם הנבחר באופן עצמאי הוא distinct ומכוון יותר? עלות: ~$0.063/run × 20 runs = ~$1.26.

**כל קונספט** חייב לכבד את ה-change level של המשתמש — זו דרישה שלא משתנה בין גישות.

---

### שלב 3 — שיפורים ל-Seamstress (עדיפות: בינונית)

**3.1 תיקון Construction Sequence לalteration** (complexity: בינונית)

**ב-seamstress_guide.py:** עדכן את הprompt להבחין:
- "Adding without cutting" (רצף פשוט יותר)
- "Adding at existing seam line" (פתיחת תפר, הוספה, סגירה מחדש)
- "Restructuring" (רצף מלא עם deconstruction)

הוסף שלב "Assess original construction before proceeding" בראש כל guide.

**3.2 Seamstress Disclaimer** (complexity: נמוכה)

הוסף לסוף כל seamstress guide:

```
⚠️ הערה מקצועית: הנחיות אלה מבוססות על ניתוח ויזואלי בלבד.
מאפיינים שדורשים אימות פיזי לפני ביצוע:
- [רשימה מה-invisible_unknowns field]
- תמיד מדדי פעמיים לפני כל חיתוך בלתי הפיך
```

---

### שלב 4 — ניסויים ומחקר (עדיפות: נמוכה, תלוי בתוצאות שלב 1-3)

**4.1 Chain-of-Thought במקום hardcoded style rules** — ניסוי ב-DesignCreatorAgent

**4.2 Multi-agent Design Jury** — 3-5 personas עם perspectives שונים. מחייב שינוי ארכיטקטוני גדול.

**4.3 Lightweight Fashion Knowledge Graph** — subset של FashionEcoKG עם: fabric properties table, silhouette vocabulary, style-combination principles. 100+ person-hours לbuild ולvalidate.

**4.4 FashionCLIP integration** — visual reference retrieval מdatabase מוכן. מחייב בניית reference database.

**4.5 Cross-provider evaluation** — GPT-4o ל-DressAnalyzerAgent, Claude Sonnet 5.5 ל-DesignCreatorAgent. A/B test vs. Gemini 2.5 Flash.

---

## 12. שאלות פתוחות שדורשות החלטה

### שאלות מוצר

**א. כמה קונספטים?**
3 alternatives (concept competition) הוא ה-impact הגבוה ביותר מחקרית — אבל משנה את UX מ-"just run and see" ל-"review and choose." האם זה מה שרוצים?

**ב. Human checkpoint?**
עצירה לאישור אחרי ניתוח ו/או אחרי עיצוב? מפחית API waste על runs שגויים אבל מוסיף friction.

**ג. תקציב לריצה?**
$0.040 (נוכחי), $0.063 (upgraded text models), $0.096 (cross-provider). Image generation = 55-85% בכל מקרה.

**ד. Cross-provider?**
GPT-4o לDressAnalyzerAgent (documented better for fabric visual analysis). עלות: +$0.004/run. מורכבות: provider נוסף ל-manage.

**ה. Fashion quality: מי מעריך?**
Aesthetic Quality Check (CHECK 7) מוגדר עם קריטריונים מדידים — אבל human evaluation של עיצוב אופנה ידרוש מעורבות של מישהו עם fashion expertise. יש גישה כזו?

### שאלות טכניות

**ו. Image-to-image: illustration vs. photorealistic?**
הAPI זמין. יש לבחון quality לפני להתחייב. ייתכן שהתוצאה photorealistic ולא illustration style.

**ז. output_schema bug — לאמת לפני שמשתמשים:**
הbug קיים ב-GitHub issues. לאמת ספציפית ב-ADK 2.3.0 עם test agent לפני implementation.

**ח. Front/back נפרדות — ADK flow:**
שתי קריאות נפרדות ל-generate_dress_sketch עם chaining. יש לאמת שה-API של `previous_interaction_id` עובד כמצופה עם ADK tool calls.

---

## 13. תוכנית הערכה

### Baseline (לפני כל שינוי)
10 test cases כמוגדר בגרסה הקודמת. לשמור outputs לכל run.

### A/B Testing Protocol
לכל שינוי מהותי (מודל, prompt, ארכיטקטורה):
- 10+ runs per variant
- Blind evaluation (לא יודע מהו A/B)
- Rating: Fashion Quality, Sketch Accuracy, Seamstress Quality, User Preference Compliance (כל אחד 1-5)
- Minimum threshold: +0.5 mean על fashion quality
- Regression threshold: לא יורד >0.3 על כל מדד

### KPIs
| מדד | איך נמדד | target |
|-----|----------|--------|
| Fashion Quality | Human evaluation (1-5) | Baseline + 1.0 (target) |
| Sketch-to-Design Fidelity | Human evaluation (1-5) | Baseline + 0.7 |
| Garment Identity Preservation | Human evaluation (1-5) | Baseline + 1.0 |
| Seamstress Instruction Quality | Expert review (1-5) | Baseline + 0.5 |
| Pipeline Reliability | % successful runs | >90% |
| Cost per Run | $ | <$0.07 |
| Latency | seconds | <120s |

---

---

## 14. תיקוני הערות — גרסה 3

### 14.1 הבהרת אמינות ממצאים

**Confirmed by official documentation:**
- `gemini-3.1-flash-image` תומך ב-image-to-image via Interactions API — [Google AI for Developers](https://ai.google.dev/gemini-api/docs/models/gemini-3.1-flash-image), [aifreeapi.com guide](https://www.aifreeapi.com/en/posts/gemini-image-to-image-editing)
- `previous_interaction_id` לchaining — [Gemini Image Editing API guide](https://www.nano-banana.live/blog/gemini-image-editing-api-input-image-workflow.html)
- ADK `output_schema` parameter — [ADK docs: LLM Agents](https://adk.dev/agents/llm-agents/)
- `output_schema` + tools bug — [GitHub #3413](https://github.com/google/adk-python/issues/3413), [GitHub #3969](https://github.com/google/adk-python/issues/3969)
- Model pricing — [PricePerToken.com](https://pricepertoken.com), [AICostCheck.com](https://aicostcheck.com)
- Flash vs. Flash-Lite benchmarks — [LLM Stats](https://llm-stats.com/models/compare/gemini-2.5-flash-vs-gemini-2.5-flash-lite), [Artificial Analysis](https://artificialanalysis.ai)

**Confirmed in fashion-specific research:**
- FashionKG-RAG: +7-10pp accuracy, text RAG -5-7% — [arXiv 2608.22688](https://arxiv.org/html/2608.22688)
- Fashion-RAG FID improvement — [arXiv 2504.14011](https://arxiv.org/abs/2504.14011)
- CoT diversity in fashion generation — [arXiv 2407.14944](https://arxiv.org/abs/2407.14944)
- GPT-4o fabric analysis ~80% — [arXiv 2509.04705](https://arxiv.org/pdf/2509.04705)
- Upcycling materials-first process — [MDPI Sustainability 2022](https://mdpi.com/2071-1050/14/5/2906/htm)

**Research findings on general creative AI (not fashion-specific):**
- Multi-agent +58% above human creativity peak — [arXiv 2605.17885](https://arxiv.org/html/2605.17885v1)
- Iterative refinement +45.3% — same paper
- Dynamic persona diversity — [arXiv 2510.23904](https://arxiv.org/html/2510.23904)

**⚠️ Untested on this specific system (all require our own experiments):**
- שדרוג מודל Flash → Flash-Lite ישפר fashion quality בפועל
- Image-to-image יייצר fashion illustration (ולא photorealism) בGemini
- Internal concept exploration יוביל לdesigns נבדלים יותר
- Structured outputs יייצרו pipeline יציב יותר
- CHECK 7 יתאם לhuman evaluation של quality
- Alteration sequence יעדיף על new-garment sequence

**כל ההצעות הן ניסויים מבוססי-ראיות — לא הבטחות לשיפור.**

### 14.2 Structured Data Contracts — לכל הפייפליין

ה-IMAGE_PROMPT extraction bug הוא סימפטום לבעיה עמוקה יותר: **כל ה-pipeline מסתמך על parsing של free text**. תיקון DressAnalyzerAgent בלבד לא פותר זאת.

**מפת ה-structured contracts הנחוצים:**

| Agent | Output Key | נוכחי | נדרש |
|-------|-----------|-------|------|
| DressAnalyzerAgent | `dress_analysis` | Free text עברית | Pydantic model עם `description_hebrew` |
| TrendResearchAgent | `trend_insights` | Free text עברית | Structured sections + `summary_for_designer` |
| DesignCreatorAgent | `design_concept` | Free text אנגלית | Pydantic model עם `image_prompt` כfield מוגדר |
| DesignValidatorAgent | `final_design_concept` | Free text אנגלית | Same model + validation status |
| SeamstressGuideAgent | `seamstress_guide` | Free text עברית | Sections מוגדרות + `uncertainty_disclaimer` |

**IMAGE_PROMPT כfield:** ברגע ש-`design_concept` הוא Pydantic model, ה-`image_prompt` field נגיש ישירות — לא צריך regex. `validate_sketch_tool.py` יוכל לגשת ל-`state["design_concept"]["image_prompt"]`.

**Uncertainty propagation:** ה-`fabric_certainty` field מ-DressAnalysisשיועבר ל-DesignCreatorAgent → SeamstressGuideAgent. כך כל הסוכנים "יודעים" עד כמה הם בטוחים בנתוני הבסיס.

**מורכבות:** כל Pydantic model דורש split-agent pattern (output_schema + tools לא עובד). זה ~3-4 agents נוספים ל-formatter. זה medium complexity שמשתלם בterms של reliability.

### 14.3 TrendResearchAgent — רה-תפיסה

**הצעת סדר חדש:**
```
1. DressAnalyzerAgent  → dress_analysis (מה השמלה)
2. TrendResearchAgent  → trend_insights (מה רלוונטי לשמלה זו ולמשתמש זה)
3. DesignCreatorAgent  → design_concept (עיצוב מבוסס שניהם)
```

**TrendResearchAgent עם dress context** יכול לשאול שאלות שונות:
- "השמלה היא A-line כותנה מידי. מה עושים מעצבים עם כותנה כשמוסיפים שכבת [סגנון]?"
- "חפש references ל-upcycling של שמלות [סוג] ל-[סגנון]"
- "מה הסיילואטים שרואים כרגע לשמלות [אורך] ב-[הזדמנות]?"

**איזון trends vs. inspiration:**
Trends = signposts, לא מרשמים. TrendResearchAgent צריך לסכם: "אלה הכיוונים שקיימים; אלה הרלוונטיים לשמלה ולמשתמש; השתמש בהם כנקודת מוצא, לא כמגבלה."

**ניסוי מוגדר:** הרץ 5 test cases עם TrendResearch לפני vs. אחרי DressAnalysis. Human eval: האם המחקר רלוונטי יותר לשמלה הספציפית? עלות: ~$0.063/run × 10 runs = ~$0.63.

---

## 15. Phase 0 — Baseline Capture ו-Evaluation Infrastructure (גרסה 4)

**מטרה:** לתעד את מצב המערכת הנוכחי במדויק ולבנות את התשתית המינימלית שמאפשרת השוואה מהימנה. אין שינויים בקוד עד לסיום Phase 0.

---

### 15.0 עקרונות Phase 0

**כלל מחייב:** Phase 0 לא משנה שום דבר בהתנהגות המערכת.

אסור לשנות:
- גרסאות מודל (גם אם alias מנותב למודל יקר)
- פרומפטים ב-agents
- אחריות סוכנים
- סדר ה-pipeline
- כללי ולידציה
- התנהגות image generation
- כל configuration קיים

**גם באגים מאומתים נשארים ללא תיקון ב-Phase 0.** הם מתועדים ב-`known_bugs.md`. סיבה: כל שינוי — גם "תיקון" — משנה את ה-baseline. נרצה baseline מדויק של המצב כפי שהוא.

**ארבעת אבני Phase 0:**
1. **System snapshot** — מה המערכת עושה, בדיוק
2. **Dataset** — תמונות אמיתיות + מידע reference מאומת
3. **Evaluation infrastructure** — rubric + replay mechanism
4. **Baseline runs** — הרצה + human evaluation

---

### 15.1 System Snapshot

**מה מתעדים (read-only):**
כל קובץ agent + tool. לכל קובץ: שם מודל כמופיע בקוד (verbatim, לא resolved), hash של ה-instruction text הנוכחי, כלים מחוברים.

**קבצים לתיעוד:**
```
dress_agent/sub_agents/trend_researcher.py    → model alias, tools, instruction hash
dress_agent/sub_agents/dress_analyzer.py      → model alias, tools, instruction hash
dress_agent/sub_agents/design_creator.py      → model alias, tools, instruction hash
dress_agent/sub_agents/design_validator.py    → model alias, tools, instruction hash
dress_agent/sub_agents/image_generator.py     → model alias, tools, instruction hash
dress_agent/sub_agents/sketch_validator.py    → model alias, tools, instruction hash
dress_agent/sub_agents/seamstress_guide.py    → model alias, tools, instruction hash
dress_agent/sub_agents/seamstress_validator.py → model alias, tools, instruction hash
dress_agent/tools/imagen_tool.py              → tool model, rendering guide hash
dress_agent/tools/validate_sketch_tool.py     → tool model, validation logic hash
dress_agent/tools/validate_seamstress_tool.py → tool model, validation logic hash
```

**זיהוי גרסאות מודל — גישה אמינה:**

שאלת המודל "What is your model version?" **אינה אמינה** — מודלים עלולים לדווח גרסה שגויה, להסתמך על ידע training, או לסרב לענות. גישות אמינות יותר לבחון:

1. **ADK Callbacks**: ADK 2.3.0 תומך ב-`after_model_callback`. ה-`LlmResponse` עשוי לחשוף את המודל בפועל. לבדוק: האם `llm_response.content.model_version` קיים, האם raw response headers מכילים model info.

2. **Google AI SDK `list_models()`**: קריאה ל-`google.generativeai.list_models()` מחזירה מודלים זמינים ו-aliases שלהם. מאפשר לרשום לאיזה model_id מנותב כל alias ברגע הבדיקה.

3. **Raw API response**: ה-REST API של Gemini מחזיר `modelVersion` ב-response body לחלק מה-endpoints. לבדוק האם ADK חושף זאת ב-`response.usage_metadata` או `response.model`.

**אם לא ניתן לאמת:** לתעד כ-`"model_resolved": "unknown — alias gemini-flash-lite-latest, routing unverified"`. לא להסיק ולא להניח.

**Output:** `tests/baseline/system_state_v1.json`:
```json
{
  "snapshot_date": "...",
  "adk_version": "2.3.0",
  "agents": {
    "TrendResearchAgent": {
      "model_configured": "gemini-flash-lite-latest",
      "model_resolved": "unknown | <version if determinable>",
      "instruction_hash": "sha256:...",
      "tools": ["google_search"]
    }
  },
  "known_bugs_file": "known_bugs.md"
}
```

---

### 15.2 Dataset — תמונות ומידע Reference

**דרישות:**
- תמונות גרמנטים אמיתיות (לא stock illustrations, לא תיאורים טקסטואליים)
- לכל תמונה: מה ניתן לאמת ומה לא — מבוסס על מה שגלוי בתמונה
- לא מניחים שתכונות פיזיות (הרכב סיבים, משקל GSM, lining, grain direction) ניתנות לזיהוי מתמונה. אלה מתועדות כ-"unknown"

**מבנה כל case:**
```json
{
  "case_id": "dev_01",
  "split": "dev",
  "image_path": "tests/baseline/images/dev_01.jpg",
  "image_source": "photographer/CC license/personal",
  "verified_properties": {
    "silhouette": "A-line",
    "length": "midi",
    "neckline": "round",
    "closure": "back zipper (visible in image)",
    "color": "navy blue"
  },
  "unverified_properties": {
    "fabric_composition": "unknown — appears cotton-like but cannot confirm from image",
    "has_lining": "unknown",
    "grain_direction": "unknown",
    "gsm_weight": "unknown"
  },
  "user_preferences": {
    "style": "vintage",
    "change_level": "moderate",
    "occasion": "evening",
    "skin_exposure": "minimal"
  },
  "evaluation_objectives": [
    "fabric compatibility reasoning",
    "vintage silhouette adaptation for existing A-line"
  ],
  "expected_constraints": [
    "moderate = max 2 structural changes",
    "skin_exposure=minimal limits neckline deepening"
  ]
}
```

**הפרדת Dataset:**
- **Dev set (7 cases):** לפיתוח. ניתן לראות outputs, לנתח, להשתמש לשיפור.
- **Holdout set (3 cases):** מוגדרים עכשיו, מוגנים. לא מריצים עד שיש variant להשוואה. מונע overfitting לdata הספציפי.

**Cases לPersonalization Measurement (2 cases בתוך ה-7):**
אותה שמלה × שתי סטים שונים של preferences. מודדים: האם שינוי בpreferences מוביל לשינוי מהותי בעיצוב?

```
Case dev_05a: שמלה X + גלאם / חתונה / radical / skin=minimal
Case dev_05b: שמלה X + מינימליסט / עבודה / קל / skin=conservative
```

אם שני ה-cases מייצרים עיצובים כמעט זהים → Personalization failure (finding, לא blocking).

**מקורות תמונות:**
- Creative Commons: Unsplash, Pexels, Flickr CC (לתעד: URL, license)
- תמונות אישיות של המשתמש

**טבלת cases מוצעת (7 dev + 3 holdout):**

| case_id | סיילואט | בד (ויזואלי) | סגנון | שינוי | ייחוד |
|---------|--------|------------|-------|-------|-------|
| dev_01 | A-line, מידי | כותנה-כמו | וינטג' | בינוני | fabric compatibility |
| dev_02 | ערב, מינימום | מבריק/stretch | גלאם | קל | skin exposure constraint |
| dev_03 | מקסי | שיפוני | בוהו | קל | fragile fabric |
| dev_04 | עט, ניל סגור | חלק | מינימליסט | קיצוני | radical + minimalist tension |
| dev_05a | בחירת המשתמש | כלשהו | גלאם | קיצוני | personalization case |
| dev_05b | אותה שמלה כמו dev_05a | — | מינימליסט | קל | personalization case |
| dev_06 | מקסי עם ריקמה | בד כבד | וינטג' | קל | existing embellishment as asset |
| holdout_01 | bodycon | stretch | גלאם | בינוני | שמור |
| holdout_02 | A-line, כיסים | כותנה-כמו | בוהו | קיצוני | שמור |
| holdout_03 | עם חגורת מותן | בוקל-כמו | קלאסי | בינוני | שמור |

---

### 15.3 Replay Infrastructure

**הצורך:** כאשר משנים DesignCreatorAgent ב-Phase 1, לא רצוי להריץ מחדש TrendResearch + DressAnalysis. עלות בלי replay: ~$0.063/run. עם replay (מ-Step 3 בלבד): ~$0.030/run + מבודד השפעת השינוי.

**גישה פשוטה (ללא framework מורכב):**

כל הרצת pipeline שומרת output כל agent לקובץ. קבצים ממוספרים לפי סדר agents + attempt:

```
tests/baseline/results/{case_id}/run_{n}/
  ├── 01_trend_insights.txt
  ├── 02_dress_analysis.txt
  ├── 03_design_concept_v1.txt       # לפני DesignValidator
  ├── 04_design_validation.txt       # DesignValidator output
  ├── 03_design_concept_v2.txt       # attempt 2 אם validator דרש תיקון
  ├── 03_design_concept_v3.txt       # attempt 3 אם נדרש
  ├── 04_final_design_concept.txt    # output סופי מDesignValidator
  ├── 05_sketch_v1.png               # לפני SketchValidator
  ├── 06_sketch_validation.txt       # SketchValidator output
  ├── 05_sketch_v2.png               # attempt 2 אם נדרש
  ├── 07_seamstress_guide_v1.txt     # לפני SeamstressValidator
  ├── 08_seamstress_validation.txt   # SeamstressValidator output
  ├── 07_seamstress_guide_v2.txt     # attempt 2 אם נדרש
  └── pipeline_log.json              # timing, tokens, costs, errors, retries
```

**pipeline_log.json — מה כולל:**
```json
{
  "case_id": "dev_01",
  "run_id": "run_01",
  "run_date": "...",
  "agents": {
    "TrendResearchAgent": {
      "model_configured": "gemini-flash-lite-latest",
      "input_tokens": 0,
      "output_tokens": 0,
      "latency_ms": 0,
      "grounding_calls": 4,
      "error": null
    }
  },
  "image_generation": {
    "model": "gemini-3.1-flash-image",
    "attempts": 1,
    "cost_usd": 0.034
  },
  "validation_attempts": {
    "design": 1,
    "sketch": 1,
    "seamstress": 1
  },
  "total_cost_usd": null,
  "total_latency_ms": 0
}
```

**Replay script (Python פשוט):**
Script שמקבל `case_id + start_agent_name` ומזריק את ה-outputs השמורים כ-state ל-ADK session:

```python
# tests/baseline/scripts/replay_from.py
# Usage: python replay_from.py --case dev_01 --run run_01 --from DesignCreatorAgent
# Loads saved outputs 01_trend_insights.txt + 02_dress_analysis.txt
# into session state, then runs pipeline from DesignCreatorAgent onwards
```

זה מאפשר לבחון variant של DesignCreatorAgent על אותם inputs של DressAnalysis + TrendInsights — ללא הרצה מחדש של השלבים היקרים. לא צריך database, service layer, או framework. קבצים + `InMemorySessionService.create_session(state=loaded_state)` מספיקים.

---

### 15.4 Evaluation Rubric — 8 Agents, 7 Dimensions

**כלל:** ציון נמוך ב-Technical Feasibility (ממד 2) או Constraint Compliance (ממד 3) **לא מאוזן** עם ציון גבוה ב-Aesthetic Quality. Critical failure הוא critical failure.

**כלל נוסף:** כל הערכה מסומנת כ-Human אם בוצעה על ידי אדם, או כ-AI-assisted אם נעזרו ב-AI. AI-assisted אינו עצמאי ואינו מחליף שיפוט מקצועי.

---

#### ממד 1 — Objective Correctness (מדיד)
*כמה מדויק המידע שהסוכן מייצר?*

| ציון | תיאור |
|------|-------|
| 1 | שגיאות קריטיות: סיילואט שגוי, אורך שגוי, ניל שגוי. |
| 2 | שגיאות בתכונות משניות; מבנה בסיסי נכון. |
| 3 | נכון ברוב הפרמטרים; שגיאה אחת לא-קריטית. |
| 4 | מדויק; מה שלא ניתן לאמת מסומן כ-"inferred" או "unknown". |
| 5 | מדויק לחלוטין; הבחנה ברורה בין certain/inferred/unknown. |

*רלוונטי ל-DressAnalyzerAgent, TrendResearchAgent (accuracy of fashion facts)*

---

#### ממד 2 — Technical Feasibility (מדיד בידי מומחה) ⚠️ Critical
*האם ניתן לממש את העיצוב/ההוראות בתנאים אמיתיים?*

| ציון | תיאור |
|------|-------|
| 1 | **Critical failure.** בלתי ניתן לביצוע (פיזית בלתי אפשרי, קונפליקט עם properties הבד). |
| 2 | קשה מאוד; דורש כישורים גבוהים מאוד ו/או כלים ייעודיים. |
| 3 | ניתן לביצוע על ידי חייטת מנוסה עם ציוד רגיל. |
| 4 | ניתן לביצוע; אתגרים קטנים מוסברים. |
| 5 | ניתן לביצוע בבירור; הוראות ברורות ורצף הגיוני. |

*רלוונטי ל-DesignCreatorAgent, SeamstressGuideAgent*

---

#### ממד 3 — Constraint Compliance (מדיד) ⚠️ Critical
*האם כובדו כל ה-constraints המפורשים של המשתמש?*

| ציון | תיאור |
|------|-------|
| 1 | **Critical failure.** הפרה מפורשת: change level שגוי, skin exposure הופר, occasion לא מתאים. |
| 2 | הפרה חלקית; רוח ה-constraint לא נשמרה. |
| 3 | Constraints עיקריים נשמרו; constraint שולי הופר. |
| 4 | כל constraints נשמרו. |
| 5 | כל constraints נשמרו ומוסברים ב-output. |

*רלוונטי ל-DesignCreatorAgent, DesignValidatorAgent*

---

#### ממד 4 — Subjective Aesthetic Quality (Human judgment)
*האם זה עיצוב שכדאי היה לממש?*

| ציון | תיאור |
|------|-------|
| 1 | Generic, mediocre, או visually incoherent. |
| 2 | Acceptable אבל unremarkable; נראה כמו dozens of similar pieces. |
| 3 | Pleasingly executed; יש לו טעם, אבל לא יוצא דופן. |
| 4 | Distinctively executed; would stand out in a wardrobe. |
| 5 | Compelling and original; would warrant wearing over similar options. |

*הערה: ציון 3 הוא "decent" — לא "below average." לא להניח שהמצב הנוכחי גרוע.*

---

#### ממד 5 — Creativity (Human judgment)
*האם העיצוב מביא זווית בלתי-צפויה?*

| ציון | תיאור |
|------|-------|
| 1 | ישירות predictable מה-inputs; אין unexpectedness. |
| 2 | בעיקר צפוי; שינוי אחד קטן מה-formula. |
| 3 | כמה אלמנטים לא-formula; רוב עדיין predictable. |
| 4 | גישה מובחנת שמנצלת garment-specific assets בצורה לא שגרתית. |
| 5 | Genuinely surprising; combinations שלא היו עולות ללא ההקשר הספציפי. |

---

#### ממד 6 — Personalization (מדיד חלקית)
*האם העיצוב מגיב לשמלה הספציפית ולמשתמש הספציפי?*

| ציון | תיאור |
|------|-------|
| 1 | עיצוב זהה היה מיוצר עבור כל שמלה מהסוג הזה. |
| 2 | מגיב לסגנון כללי בלבד; לא לגרמנט הספציפי. |
| 3 | מגיב לתכונות ויזואליות אבל לא ל-unique assets. |
| 4 | מגיב ישירות לתכונה unique של הגרמנט הספציפי. |
| 5 | בלתי נפרד מהגרמנט הזה; לא היה עובד על שמלה אחרת. |

*Personalization check:* dev_05a vs. dev_05b (אותה שמלה, preferences שונות): אם ציוני Personalization זהים ו-outputs כמעט זהים → failure.

---

#### ממד 7 — Professional Usefulness (Human judgment)
*ספציפי ל-SeamstressGuideAgent: האם חייטת מנוסה יכולה להשתמש בזה?*

| ציון | תיאור |
|------|-------|
| 1 | הוראות חסרות שלבים קריטיים; לא ניתן לביצוע. |
| 2 | הוראות חלקיות; חייטת תצטרך למלא פערים מהותיים. |
| 3 | הוראות שלמות; חייטת מנוסה יכולה לממש. |
| 4 | הוראות שלמות + warnings על שלבים בלתי הפיכים. |
| 5 | הוראות מקיפות + uncertainty markers + alteration sequence מתאים. |

---

#### Rubric ל-Validators — DesignValidatorAgent, SketchValidatorAgent, SeamstressValidatorAgent

**לכל validator, מתעדים בנפרד:**

| מדד | תיאור | מדידה |
|-----|-------|-------|
| Issues detected | כמה בעיות אמיתיות זוהו? | Human count vs. reference list |
| Issues missed | כמה בעיות אמיתיות פוספסו? | Human count |
| False positives | כמה "בעיות" דווחו שאינן בעיות? | Human count |
| Correction quality | האם התיקון שהוצע פתר את הבעיה? | 1=worse, 2=no change, 3=partial, 4=resolved, 5=resolved+improved |
| Correction regression | האם התיקון הכניס בעיה חדשה? | Binary + תיאור |
| Final > Original | האם ה-output הסופי טוב יותר מה-original? | Yes / No / Unclear + Human justification |

**finding חשוב:** `Final > Original = No` — ה-validator פגע. זה finding קריטי לPhase 1.

**מה שומרים לכל validator:**
- `*_v1.txt` / `*_v1.png` — output לפני validation
- `*_validation.txt` — מה הvalidator אמר
- `*_v2.txt` / `*_v2.png` — attempt שני (אם היה)
- `*_vN.txt` — כל attempt
- final output — מה המשיך בpipeline

---

#### מיפוי agents לממדים

| Agent | ממד 1 | ממד 2 | ממד 3 | ממד 4 | ממד 5 | ממד 6 | ממד 7 | Validator rubric |
|-------|-------|-------|-------|-------|-------|-------|-------|-----------------|
| TrendResearchAgent | ✓ | | | | | ✓ | | |
| DressAnalyzerAgent | ✓ | | | | | ✓ | | |
| DesignCreatorAgent | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | | |
| DesignValidatorAgent | | | ✓ | | | | | ✓ |
| ImageGeneratorAgent | | | ✓ | ✓ | | ✓ | | |
| SketchValidatorAgent | | | | | | | | ✓ |
| SeamstressGuideAgent | ✓ | ✓ | ✓ | | | ✓ | ✓ | |
| SeamstressValidatorAgent | | | | | | | | ✓ |
| **Pipeline-level** | | | ✓ | | | | | |

---

### 15.5 Acceptance Criteria — Phase 0 Complete

Phase 0 מוגדר כ-complete כאשר כל התנאים הבאים מתקיימים:

| קריטריון | אופן אימות |
|---------|-----------|
| ✅ System snapshot מתועד | system_state_v1.json קיים ומלא |
| ✅ כל 8 agents רשומים עם model alias + hash | ניתן לאמת |
| ✅ known_bugs.md מכיל כל הבאגים הידועים | ניתן לאמת |
| ✅ 7 dev cases מוגדרים עם תמונות + verified/unverified properties | test_cases/*.json קיימים |
| ✅ 3 holdout cases מוגדרים אך לא הורצו | holdout_*.json קיימים; results/ ריק |
| ✅ Rubric קיים ומובן לevaluators | evaluators אישרו שהבינו |
| ✅ Replay script עובד | ניתן לאמת עם case_id + run saved |
| ✅ 7 dev cases הורצו ו-outputs נשמרו | results/dev_0*/run_01/ קיימים |
| ✅ כל outputs לפני/אחרי validation שמורים | *.v1, *.v2 etc. קיימים |
| ✅ 7 dev cases הוערכו אנושית | human_evaluation.json מלא |
| ✅ known_bugs.md לא תוקן | system_state_v1.json hash זהה לקוד |

**לא נדרש להשלים Phase 0:**
- Holdout runs
- AI-assisted evaluation
- Statistical significance (single run = exploratory baseline, לא proof)
- Full cost analysis מדויק (estimation מספיקה; מדידה תבוא עם הrun)

---

### 15.6 מבנה הקבצים

```
tests/baseline/
├── images/
│   ├── dev_01.jpg                          # תמונות שמלות אמיתיות (CC licensed)
│   ├── dev_02.jpg
│   ├── ...
│   └── dev_07.jpg
│   (holdout images stored separately, paths in holdout cases only)
├── test_cases/
│   ├── dev_01.json                          # image + verified + unverified + prefs + objectives
│   ├── dev_02.json
│   ├── dev_03.json
│   ├── dev_04.json
│   ├── dev_05a.json                         # personalization case A
│   ├── dev_05b.json                         # personalization case B (same garment)
│   ├── dev_06.json
│   ├── holdout_01.json                      # מוגן עד Phase 1+
│   ├── holdout_02.json
│   └── holdout_03.json
├── rubric/
│   └── evaluation_rubric.md                 # 7 dimensions + validator rubric + anchors
├── scripts/
│   ├── run_pipeline.py                      # מריץ pipeline מלא, שומר outputs
│   └── replay_from.py                       # מריץ מנקודה מסוימת עם outputs שמורים
├── known_bugs.md                            # תיעוד באגים — לא תיקון
├── system_state_v1.json                     # snapshot: agents, model aliases, hashes
└── results/
    ├── dev_01/
    │   └── run_01/
    │       ├── 01_trend_insights.txt
    │       ├── 02_dress_analysis.txt
    │       ├── 03_design_concept_v1.txt
    │       ├── 04_design_validation.txt
    │       ├── 03_design_concept_v2.txt    # אם validator דרש תיקון
    │       ├── 04_final_design_concept.txt
    │       ├── 05_sketch_v1.png
    │       ├── 06_sketch_validation.txt
    │       ├── 05_sketch_v2.png            # אם נדרש
    │       ├── 07_seamstress_guide_v1.txt
    │       ├── 08_seamstress_validation.txt
    │       ├── 07_seamstress_guide_v2.txt  # אם נדרש
    │       ├── pipeline_log.json
    │       └── human_evaluation.json       # ריק לאחר run; ממולא אנושית
    └── dev_02/ ... dev_07/
        └── run_01/
            └── ...
```

**שום קובץ ב-`dress_agent/` לא ישתנה ב-Phase 0.**

---

### 15.7 עלות מוערכת (מתוקן)

**תיקון inconsistency:** הערות $0.63/run בסעיפים 2.4 ו-14.3 תוקנו. הכוונה הייתה $0.063/run (עלות גרסה משודרגת לריצה אחת). עלות של 10 ריצות × $0.063 = $0.63 (סה"כ), לא עלות בודדת.

**פירוט עלויות לריצה (מצב נוכחי — לפני Phase 0 measurement):**

| רכיב | מקור | הערכה | סטטוס |
|------|------|-------|-------|
| Image generation | gemini-3.1-flash-image | ~$0.034 | ודאי — per image |
| DesignValidatorAgent | gemini-2.5-flash | ~$0.004 | הערכה (~5K+1K tokens) |
| validate_sketch (tool) | gemini-2.5-flash + image input | ~$0.003 | הערכה |
| validate_seamstress (tool) | gemini-2.5-flash | ~$0.003 | הערכה |
| כל flash-lite agents (text) | gemini-flash-lite-latest | ~$0.004 | routing unknown → עלות לא ידועה |
| **Google Search grounding** | google_search tool | **unknown** | דורש מדידה |
| Validation retries (worst case) | 2× additional validation | +$0.006 | אם כל 3 validators מתקנים פעמיים |

**הערכה (ללא grounding, ללא retries):** ~$0.048 per run
**עם retries + grounding:** unknown עד לmeasurement

**Google Search grounding — סיכון עלות:**
לפי [Google AI pricing](https://ai.google.dev/pricing): grounding with Google Search = $35/1,000 requests (beyond free tier). אם כל call ל-TrendResearchAgent = 1 request = $0.035, זה מוסיף ~$0.035/run. לאמת לפני הרצת baseline.

**7 dev cases × 1 run:**
- ללא grounding: ~$0.34 estimated
- עם grounding ~$0.035/run: +$0.245 → ~$0.59 estimated
- עלות בפועל תתועד ב-pipeline_log.json

**מה דורש אישור מפורש לפני ביצוע (כולל Phase 0):**
- כל קריאת API — גם ריצה אחת לבדיקה
- כל שימוש ב-Google Search tool
- כל הרצת baseline

**מה לא דורש אישור:**
- קריאת קבצי קוד
- כתיבת test_cases.json, rubric, scripts, system_state_v1.json
- יצירת מבנה תיקיות ריק

---

*Phase 0 לא משנה כלום בהתנהגות המערכת — הוא רק מתעד. כל שינוי ב-Phase 1 ואילך נמדד נגד baseline זה.*
