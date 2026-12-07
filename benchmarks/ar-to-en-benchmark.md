# بنچمارک ترجمهٔ عربی به انگلیسی — Arabic → English Translation Benchmark

**کتاب مبدأ:** مسار الشیعة في مختصر تواریخ الشریعة (`masar-al-shia`) — `content/ar/book.json`
**مسیر مخزن:** `/home/seyal/Eshia-books/masar-al-shia`

این بنچمارک **فقط ارزیابی** است؛ هیچ ترجمهٔ انبوهی اجرا نشده و متن مبدأ دست‌نخورده است. نمونه‌ها عیناً و بدون هیچ ویرایشی از پاراگراف‌های متوالیِ همان فصل برداشته شده‌اند.

## پرامپت مشترک (برای هر ۴ مدل یکسان)

```text
Translate the following Arabic text into natural, idiomatic, literary English.

Requirements:
- Faithful to the Arabic: no omission and no addition. Everything in the source must appear in the translation, including numbers and reference markers in parentheses.
- Preserve the paragraph structure exactly as given (one source paragraph = one English paragraph).
- Where culture-specific or historical terms occur, find precise equivalents; do not paraphrase them away.
- Output ONLY the English translation. No preamble, no introduction, no explanation, no commentary, no notes, no headings.

<ARABIC>
{text}
</ARABIC>
```

---

## نمونه ۱ — نثر ادبی و توصیفی

- **فصل:** شهر رجب (`ch-015`)
- **حجم:** 2 پاراگراف · 105 کلمه
- **چه چیزی را می‌سنجد:** Literary / descriptive prose: epithet and etymology (الشهر الأصم), triple parallel negation, and the triadic hadith formulation.

### متن عربی اصلی

شهر رجب هو آخر أشهر الحرم في السنة على الترتيب الذي قد دمنا، وبينا أن أول شهورها شهر رمضان. وهو شهر عظيم البركة، شريف، لم تزل الجاهلية تعظمه قبل مجئ الاسلام، ثم تأكد شرفه وعظمه في شريعة النبي صلى الله عليه وآله. وهو الشهر الأصم، وإنما سمي بذلك لأن العرب لم تكن تغير (1) فيه، ولا ترى الحرب وسفك الدماء، وكان لا يسمع فيه حركة السلاح، ولا صهيل الخيل، ولا أصوات الرجال في اللقاء والاجتماع.

ويستحب صيامه، فقد روي عن أمير المؤمنين عليه السلام أنه كان يصومه ويقول: رجب شهري، وشعبان شهر رسول الله صلى الله عليه وآله، وشهر رمضان شهر الله عز وجل (2).

### ترجمهٔ انگلیسی مدل‌ها

#### `qwen3.8-flash`

> **زمان پاسخ:** 82.6 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 196 کلمه

```markdown
The month of Rajab is the last of the Sacred Months in the year, according to the order we have set out, and we have made clear that the first of its months is Ramadan. It is a noble month of great blessing; the Age of Ignorance had not ceased to magnify it before the advent of Islam, and its nobility and greatness were then confirmed in the Sharia of the Prophet, God bless him and his household. It is the Silent Month, and it was named so only because the Arabs would not make raids (1) in it, nor would they look upon war and the shedding of blood; in it the stirring of weapons was not heard, nor the neighing of horses, nor the voices of men in encounter and assembly.

It is recommended to fast in it, for it has been narrated from the Commander of the Faithful, peace be upon him, that he used to fast it and say: Rajab is my month, Sha'ban is the month of the Messenger of God, God bless him and his household, and the month of Ramadan is the month of God, Mighty and Majestic (2).
```

#### `SubQ Savant 1.4 Free`

> **زمان پاسخ:** 122.9 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 200 کلمه

```markdown
The month of Rajab is the last of the sacred months of the year according to the order we have already set out, and we have explained that the first of its months is the month of Ramadan. It is a month of great blessing, noble; the Age of Ignorance had never ceased to venerate it before the coming of Islam, and then its nobility and greatness were confirmed in the law of the Prophet, peace and blessings be upon him and his family. It is the Deaf Month, and it was named that only because the Arabs would not raid in it (1), nor would war and bloodshed be seen, and in it could be heard neither the movement of weapons, nor the neighing of horses, nor the voices of men in encounter and assembly.

Fasting in it is recommended, for it has been narrated from the Commander of the Faithful, peace be upon him, that he used to fast it and say: Rajab is my month, Sha'ban is the month of the Messenger of God, peace and blessings be upon him and his family, and the month of Ramadan is the month of God, Mighty and Majestic (2).
```

#### `Beam Contributor`

> **زمان پاسخ:** 19.0 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 189 کلمه

```markdown
Rajab is the last of the sacred months of the year in the order that we have set forth, and we have shown that the first of them is the month of Ramadan. It is a month of great blessing, noble; the Jahiliyyah never ceased to venerate it before the coming of Islam, then its honor and greatness were confirmed in the law of the Prophet, may God bless him and his family. It is the deaf month, and it was named thus because the Arabs did not raid (1) in it, nor did they see war and the shedding of blood, and in it the movement of weapons was not heard, nor the neighing of horses, nor the voices of men in meeting and assembly.

It is recommended to fast it, for it has been narrated from the Commander of the Faithful, peace be upon him, that he used to fast it and say: “Rajab is my month, Sha'ban is the month of the Messenger of God, may God bless him and his family, and the month of Ramadan is the month of God, Mighty and Majestic.” (2).
```

#### `Iceman Contributor Free`

> **زمان پاسخ:** 68.8 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 203 کلمه

```markdown
The month of Rajab is the last of the Sacred Months in the year according to the order we have long followed, and we have already made clear that the first of them is the month of Ramadan. It is a month of immense blessing and nobility; the Age of Ignorance never ceased to hold it in veneration before the coming of Islam, and thereafter its nobility and greatness were confirmed in the sacred law of the Prophet, may God bless him and his Household. It is the Deaf Month, and it was so named because the Arabs would not launch raids (1) in it, nor countenance war and the shedding of blood, and no clatter of arms, no neighing of horses, and no voices of men in encounter and assembly were to be heard within it.

It is recommended to fast during it, for it has been narrated from the Commander of the Faithful, peace be upon him, that he used to fast it and would say: “Rajab is my month, Sha‘ban is the month of the Messenger of God, may God bless him and his Household, and the month of Ramadan is the month of God, the Exalted and Majestic (2).”
```

---

## نمونه ۲ — جملات پیچیده و مفهومی

- **فصل:** الاهداء (`ch-004`)
- **حجم:** 3 پاراگراف · 147 کلمه
- **چه چیزی را می‌سنجد:** Complex conceptual prose: long compound sentences, nested relative clauses and pronoun references, abstract fiqh vocabulary, parenthetical notes and numeric reference markers.

### متن عربی اصلی

هذا الباب (1)، من حلية أهل الإيمان، ومما يقبح إغفاله بأهل الفضل والإيمان.

ولم يزل الصالحون من هذه العصابة - حرسها الله - على مرور الأوقات يراعون هذه التواريخ، لإقامة العبادات فيها، والقرب بالطاعات، واستعمال ما يلزم العمل به في الأيام، (2) المذكورات، وإقامة حدود الدين في فرق ما بين أوقات المسار والأحزان.

وقد كان بعض مشايخنا من أهل النقل - وفقهم الله - (3) رسم في هذا المعنى طرفا يسيرا لم يأت به على ما في النفس من الإيثار، وأخل بجمهور ما يراد العمل منه (4) لما كان عليه من الاختصار، وأنا بمشيئة الله وعونه، مثبت في هذا الكتاب، أبوابا تحتوي على ما سلف مما (5) ذكرناه، وتتضمن من الزيادة ما يعظم الفائدة به لمن تأمله وتبينه وقرأه، (6) فإذا (7) انتهيت في كل فصل منه إلى ذكر الأعمال، شرحت منها ما كان القول مفيدا له على الإيجاز، وبينت عن كل عمل أعرب (8) الخبر عنه

### ترجمهٔ انگلیسی مدل‌ها

#### `qwen3.8-flash`

> **زمان پاسخ:** 160.0 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 227 کلمه

```markdown
This chapter (1) is part of the adornment of the people of faith, and among the things it would be unseemly for the people of virtue and faith to neglect.

The righteous among this company—may God guard it—have never ceased, with the passing of times, to observe these dates, to establish acts of worship in them, to draw near through acts of obedience, to put into practice what must be done on the days (2) mentioned, and to uphold the bounds of religion in distinguishing between times of joy and times of grief.

Indeed, some of our masters among the people of transmitted reports—may God grant them success—(3) outlined in this connection only a slight portion, which did not fulfill what the heart would prefer, and neglected the greater part of what was intended to be acted upon (4), owing to the brevity to which it was confined. I, by God’s will and help, set down in this book chapters containing what has gone before of what (5) we have mentioned, and including such additions as magnify the benefit for whoever ponders it, discerns it, and reads it, (6) so when (7) you come, in each chapter thereof, to the mention of deeds, I explain of them whatever can be usefully stated in brief, and I make clear every deed about which the report speaks plainly (8).
```

#### `SubQ Savant 1.4 Free`

> **زمان پاسخ:** 112.3 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 233 کلمه

```markdown
This chapter (1) is part of the ornament of the people of faith, and of that which it ill becomes the people of excellence and faith to neglect.

The righteous of this company—may God guard it—have never ceased, through the passing of the times, to observe these dates, to establish the acts of worship at them, to seek nearness through acts of obedience, to apply what must be applied in the days (2) mentioned, and to uphold the bounds of the religion in what distinguishes the times of joy from those of grief.

Some of our elders among the people of transmission—may God grant them success (3)—had sketched on this subject a brief outline that did not attain to what the soul prefers, and had omitted the bulk of what was meant to be put into practice from it (4), because of his concision. And I, by the will and help of God, am setting down in this book chapters containing what has gone before of what (5) we have mentioned, and comprising such addition as makes the benefit great for whoever ponders it, examines it, and reads it (6). And when (7) I reach, in each chapter of it, the mention of deeds, I explain, concisely, such of them as it is useful to speak of, and I make clear, concerning every deed, what the report has set forth (8) about it.
```

#### `Beam Contributor`

> **زمان پاسخ:** 13.0 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 227 کلمه

```markdown
This chapter (1) is among the adornment of the people of faith, and among that whose neglect is unseemly for people of merit and faith.

The righteous of this band—may God protect them—have continually, with the passage of time, observed these dates: to perform acts of worship in them, to draw near through acts of obedience, to apply what must be practiced in the days (2) mentioned, and to uphold the bounds of religion in distinguishing between times of joy and times of sorrow.

Some of our shaykhs from the people of transmission—may God grant them success—(3) sketched in this meaning a small portion; it did not attain what the soul prefers, and it fell short of the majority of what is intended to be practiced from it (4), because of the brevity that characterized it. And I, by the will of God and His help, am setting down in this book chapters that contain what has preceded of that which (5) we mentioned, and that include, among the additions, what greatly increases the benefit for whoever reflects on it, discerns it, and reads it (6). So when (7) I reach, in each chapter of it, the mention of the deeds, I will explain from them what statement is useful to it concisely, and I will clarify about each deed the most eloquent (8) report concerning it.
```

#### `Iceman Contributor Free`

> **زمان پاسخ:** 94.1 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 238 کلمه

```markdown
This chapter (1) is one of the adornments of the people of faith, and among those matters whose neglect is unbecoming in people of virtue and faith.

The righteous among this community—may God guard it—have never ceased, throughout the passage of time, to observe these dates, so as to establish acts of worship therein, to draw near through acts of obedience, to perform what must be carried out on the days, (2) aforementioned, and to uphold the ordinances of the religion by distinguishing between times of joy and times of sorrow.

Some of our masters among the people of transmission—may God grant them success— (3) sketched on this subject a brief outline, yet did not present it in the manner one would have preferred, and omitted the greater part of what was meant to be practiced from it (4) on account of the brevity to which it was confined. I, by the will and help of God, shall set down in this book chapters containing what has gone before of what (5) we have mentioned, and comprising such additions as will yield great benefit to whoever contemplates it, examines it, and reads it, (6) so that (7) when I come, in each of its sections, to the mention of the acts, I shall explain from among them, concisely, that for which explanation is beneficial, and I shall make clear every act of which (8) the report has spoken
```

---

## نمونه ۳ — روایت روان / گفت‌وگو

- **فصل:** شهر ربيع الأول (`ch-011`)
- **حجم:** 2 پاراگراف · 121 کلمه
- **چه چیزی را می‌سنجد:** Fluent narrative with reported speech and emotion — tests idiomatic English and story tone.

### متن عربی اصلی

وفيها كان مبيت أمير المؤمنين علي بن أبي طالب عليه السلام على فراش رسول الله صلى الله عليه وآله ومواساته له بنفسه، حتى نجا عليه السلام من عدوه، فحاز بذلك أمير المؤمنين عليه السلام شرف الدنيا والدين، وأنزل الله تعالى مدحه لذلك في القرآن المبين (1)، وهي ليلة فيها عظيمة الفخر لمولى (2) المؤمنين، بما يوجب (3) مسرة أوليائه المخلصين.

وفي صبيحة هذه الليلة صار المشركون إلى باب الغار عند ارتفاع النهار لطلب النبي صلى الله عليه وآله، فستره الله تعالى عنهم، وقلق أبو بكر بن أبي قحافة - وكان معه في الغار - بمصيرهم إلى بابه، وظن أنهم سيدركونه، فحزن لذلك وجزع، فسكنه النبي صلى الله عليه وآله، ورفق به، وقوى نفسه بما وعده من النجاة منهم، وتمام الهجرة له.

### ترجمهٔ انگلیسی مدل‌ها

#### `qwen3.8-flash`

> **زمان پاسخ:** 314.1 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 215 کلمه

```markdown
And on that night, the Commander of the Faithful, Ali ibn Abi Talib (peace be upon him), lay upon the bed of the Messenger of God (God bless him and his progeny), offering his own life for him, until the Messenger, peace be upon him, escaped from his enemy. Thereby the Commander of the Faithful (peace be upon him) won the honor of this world and of religion, and God the Most High revealed praise of him for that in the Clear Qur'an (1). And it is a night of great glory for the master (2) of the faithful, because of what necessitates (3) the delight of his sincere friends.

And on the morning of this night, the polytheists went to the mouth of the cave when the sun had risen high, seeking the Prophet (God bless him and his progeny), and God the Most High concealed him from them. Abu Bakr ibn Abi Quhafa—and he was with him in the cave—became anxious at their coming to its entrance, and thought that they would overtake him. He was grieved thereby and alarmed, and the Prophet (God bless him and his progeny) calmed him, treated him gently, and strengthened his spirit with what he promised him of deliverance from them and the completion of his Hijra.
```

#### `SubQ Savant 1.4 Free`

> **زمان پاسخ:** 153.5 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 216 کلمه

```markdown
And on that night the Commander of the Faithful, Ali ibn Abi Talib, peace be upon him, passed the night in the bed of the Messenger of God, may God bless him and his family, sacrificing himself for him, until he, peace be upon him, escaped from his enemy. Thereby the Commander of the Faithful, peace be upon him, won the glory of this world and of religion, and God Most High sent down praise of him on that account in the Clear Qur’an (1). It is a night of mighty glory for the Master (2) of the believers, in what entails (3) the delight of his sincere friends.

And on the morning after that night the polytheists went to the mouth of the cave when the day had risen, seeking the Prophet, may God bless him and his family. God Most High concealed him from them, and Abu Bakr ibn Abi Quhafa—who was with him in the cave—grew anxious at their coming to its mouth, thinking they would overtake him; he grieved at that and was seized with alarm. The Prophet, may God bless him and his family, calmed him, was gentle with him, and strengthened his soul with what he promised him of deliverance from them and the completion of the Hijra for him.
```

#### `Beam Contributor`

> **زمان پاسخ:** 22.1 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 220 کلمه

```markdown
In it was the overnight stay of the Commander of the Faithful, Ali ibn Abi Talib, peace be upon him, on the bed of the Messenger of God, peace be upon him and his family, and his consoling him with his own self, until he, peace be upon him, was saved from his enemy; thereby the Commander of the Faithful, peace be upon him, attained the honor of this world and religion, and God Most High revealed praise of him for that in the clear Quran (1). And it is a night of great glory for the Master (2) of the Believers, with what obligates (3) the joy of his sincere friends.

And in the morning of this night the polytheists went to the mouth of the cave as the day rose, seeking the Prophet, peace be upon him and his family; so God Most High concealed him from them. And Abu Bakr ibn Abi Quhafa—who was with him in the cave—was alarmed by their coming to its entrance, and thought they would reach him; so he grieved at that and was distressed. Then the Prophet, peace be upon him and his family, calmed him, was gentle with him, and strengthened his spirit with what he promised him of deliverance from them and the completion of the Hijra for him.
```

#### `Iceman Contributor Free`

> **زمان پاسخ:** 69.9 ثانیه · **تعداد تلاش:** 1 · **خروجی:** 218 کلمه

```markdown
On that night, the Commander of the Faithful, Ali ibn Abi Talib, peace be upon him, spent the night upon the bed of the Messenger of God, may God bless him and his progeny, sacrificing his own life for his sake, until he, peace be upon him, escaped from his enemy. Thereby the Commander of the Faithful, peace be upon him, attained the honor of this world and of religion, and God Almighty sent down His praise of him for that in the Manifest Qur’an (1). It is a night of immense pride for the Master (2) of the Faithful, such as brings (3) joy to his sincere devotees.

On the morning of that night, the polytheists made their way to the entrance of the cave when the day had risen high, seeking the Prophet, may God bless him and his progeny; but God Almighty concealed him from them. Abu Bakr ibn Abi Quhafah—who was with him in the cave—grew anxious at their coming to its entrance, thinking they would overtake him, and he grieved at that and fell into distress. But the Prophet, may God bless him and his progeny, calmed him, treated him gently, and strengthened his spirit with what he had promised him of deliverance from them and of the complete fulfillment of his migration.
```

---

## جدول خلاصه

| مدل | میانگین زمان (ثانیه) | سریع‌ترین | کندترین | مجموع کلمات خروجی | خطای API | ثبات |
|---|---:|---:|---:|---:|---|---|
| `qwen3.8-flash` | 185.6 | 82.6 | 314.1 | 638 | — | ۳/۳ کامل |
| `SubQ Savant 1.4 Free` | 129.6 | 112.3 | 153.5 | 649 | — | ۳/۳ کامل |
| `Beam Contributor` | 18.0 | 13.0 | 22.1 | 636 | — | ۳/۳ کامل |
| `Iceman Contributor Free` | 77.6 | 68.8 | 94.1 | 659 | — | ۳/۳ کامل |

### آمار تجمیعی هر نمونه

| نمونه | تعداد پاراگراف | کلمه | مدل‌های موفق | میانگین زمان |
|---|---:|---:|---:|---:|
| نمونه ۱ — نثر ادبی و توصیفی | 2 | 105 | 4/۴ | 73.3 |
| نمونه ۲ — جملات پیچیده و مفهومی | 3 | 147 | 4/۴ | 94.8 |
| نمونه ۳ — روایت روان / گفت‌وگو | 2 | 121 | 4/۴ | 139.9 |

### مشاهدات فنی

#### ۱. پایداری و خطاهای API

| مورد | نتیجه |
|---|---|
| فراخوانی‌های موفق | **۱۲ از ۱۲** |
| تلاش موردنیاز | همه در **attempt = ۱** — هیچ `RATE_LIMIT`، timeout یا پاسخ خالی |
| خروجی بدون ترجمه / با مقدمه | **۰** — هر ۱۲ خروجی دقیقاً با جملهٔ عربی شروع شد، بدون هیچ preamble، توضیح، عنوان یا حاشیه‌نویسی |
| یک خطای گذرا پیش از اجرا | `opencode-go/qwen3.8-flash` در تست دود (smoke test) یک بار `ModelNotFoundError` (HTTP 404) داد و بلافاصله با retry سالم شد؛ در خودِ بنچمارک ۳/۳ بار سالم بود. به‌نظر می‌آید مسابقهٔ reload شدن فهرست مدل‌ها در سرویس محلی باشد — در پایپ‌لاین واقعی باید retry داشته باشد (که `aiclient.py` دارد). |

#### ۲. سرعت (Latency، ثانیه)

| نمونه | `qwen3.8-flash` | `SubQ Savant 1.4 Free` | `Beam Contributor` | `Iceman Contributor Free` |
|---|---:|---:|---:|---:|
| ۱ — ادبی | 82.6 | 122.9 | **19.0** | 68.8 |
| ۲ — پیچیده | 160.0 | 112.3 | **13.0** | 94.1 |
| ۳ — روایت | **314.1** | 153.5 | 22.1 | 69.9 |
| **میانگین** | 185.6 | 129.6 | **18.0** | 77.6 |
| **بیشترین/کمترین (پراکندگی)** | 3.8× | 1.4× | 1.7× | 1.4× |

- **`Beam Contributor` سریع‌ترین است: ۱۸٫۰ ثانیه در میانگین — ۱۰٫۳× سریع‌تر از `qwen3.8-flash`.**
- **ناپایدارترین:** `qwen3.8-flash` با پراکندگی ۳٫۸× (از ۸۲٫۶ تا ۳۱۴٫۱ ثانیه) — هر سه نمونه روی یک مدل، سرعتی بین ۴ برابر فرق دارد؛ یعنی احتمالاً صف‌کشی روی تریر رایگان، نه تفاوت در پیچیدگی متن (نمونهٔ ۳ ساده‌ترین بود اما کندترین).
- پایدارترین‌ها از نظر زمان: `Iceman` و `SubQ` هر دو با پراکندگی ۱٫۴×.

#### ۳. حفظ ساختار (بررسی خودکار، نه دیده‌باهر)

| بررسی | نتیجه |
|---|---|
| حفظ نشانگرهای عددی `(1)`…`(8)` | **۵۲ نشانگر از ۵۲ مورد حفظ شد (۱۰۰٪)** — در هر ۴ مدل و هر ۳ نمونه |
| حفظ تعداد پاراگراف‌ها | **۲۸ از ۲۸ (۱۰۰٪)** — نسبت ۱:۱ با مبدأ |
| نسبت بزرگ‌شدن متن (EN ÷ AR) | ۱٫۷۱× تا ۱٫۷۷× — بسیار یکنواخت بین هر ۴ مدل |

#### ۴. کیفیت: جایی که مدل‌ها واقعاً از هم جدا شدند

**دو خطای واقعی — هر دو در `Beam Contributor`:**

1. **نمونهٔ ۳ — «وَمواساته له بنفسه»** → ترجمه: *"and his consoling him with his own self"*.
   المواساة در اینجا یعنی **هم‌خوابگی/تبادلِ جای خواب** (علی بن ابی‌طالب با پیامبر جایش را عوض می‌کرد)، نه **تسلیت**. ترجمهٔ beam «consoling» است — **ترجمهٔ غلط**. سه مدل دیگر: `offering his own life` / `sacrificing himself for him` / `sacrificing his own life` (هر سه نزدیک‌ترند، هرچند «مواساة» را هم نگه نداشته‌اند).
2. **نمونهٔ ۲ — «أعرب (8) الخبر عنه»** → ترجمهٔ beam: *"the most eloquent (8) report"*.
   **أعرب** یعنی «روشن‌ترین/صريح‌ترین»، نه «فصیح‌ترین». beam واژهٔ فنی را به معنای «بلیغ» گرفته. `qwen` درست داد: *"the report speaks plainly"*.

**بهترین انگلیسی روان: `Iceman Contributor Free`** — تنها مدلی که آرایهٔ سه‌گانهٔ نفی را طبیعی بازچینی کرد (*"no clatter of arms, no neighing of horses, and no voices of men…"*) و تنها مدلی که عبارت دشوارِ «بما يوجب مسرة» را بدون آزردگی باز کرد (*"such as brings joy to his sincere devotees"*). اما در نمونهٔ ۲ **شل‌تر ترجمه کرد**: «على ما في النفس» را داد *"in the manner one would have preferred"* — مرجعِ «النفس/خود» را انداخت.

**ناموفق‌ترین در عبارت‌های کلیشه‌ای:** هر ۴ مدل در «بما يوجب (3) مسرة» گیر کردند — `necessitates the delight` / `entails the delight` / `obligates the joy` هر سه خواندنی نیستند. این یک **ابهام واقعیِ متن مبدأ** است که باید در `clarify/global.yml` حل شود، نه اینکه به حال خود رها شود.

**نکتهٔ نگران‌کنندهٔ مهم — واگرایی واژگانی:**

| اصطلاح | `qwen` | `SubQ` | `Beam` | `Iceman` |
|---|---|---|---|---|
| الجاهلية | Age of Ignorance | Age of Ignorance | **Jahiliyyah** | Age of Ignorance |
| الشهر الأصم | **Silent** Month | **Deaf** Month | **deaf** month | **Deaf** Month |
| شريعة | Sharia | law | law | **sacred law** |
| القرآن المبين | Clear Qur'an | Clear Qur'an | clear Quran | **Manifest** Qur'an |
| الهجرة | Hijra | Hijra | Hijra | **migration** |
| ما في النفس | the heart | the soul | the soul | *(حذف شد)* |

**نتیجهٔ فنی:** مشکلِ واقعیِ ترجمهٔ این مخزن **روانی نیست — یکنواختی است.** حتی تک‌مدل هم بین سه پاراگراف یکسان عمل نمی‌کند؛ پس **فرستادن واژه‌نامهٔ جمعی (`glossary.yml`) در پرامپت، شرط است و نه اختیاری.** بدون آن، یک کتابِ واحد به ۵ شکلِ متفاوتِ انگلیسی درمی‌آید.

#### ۵. جمع‌بندی فنی

- **کیفیت ادبی:** `qwen3.8-flash` (مبنا) و `Iceman` نزدیک‌ترین‌ها به انگلیسی ادبی‌اند؛ `SubQ` تحت‌اللفظی‌ترین و وفادارترین به ساختار است؛ `Beam` سریع اما دو خطای واقعی در ۳۷۳ کلمهٔ مبدأ دارد.
- **سرعت:** `Beam` با ۱۸ ثانیه برای تولید انبوه مناسب است **به‌شرط** بازبینی/اعتبارسنجی بعد از تولید؛ `qwen` با میانگین ۱۸۶ ثانیه و پراکندگی ۳٫۸× برای اجرای انبوه کند و غیرقابل‌پیش‌بینی است.
- **نکتهٔ روش‌شناختی:** هر نمونه فقط **یک بار** اجرا شد؛ پایداریِ درونیِ هر مدل (همان متن را چند بار بدهی، یکسان ترجمه می‌کند؟) هنوز اندازه‌گیری نشده و **قبل از اجرای انبوه باید سنجیده شود.**
- **پیشنهاد برای قدم بعدی:** اجرای دوم با (الف) واژهٔ‌نامهٔ جمعی در پرامپت و (ب) تکرار هر نمونه ۳ بار برای سنجش پایداری درونی — و فقط بعد از آن تصمیم برای ترجمهٔ انبوه.

---

> **این فایل فقط ارزیابی است.** هیچ ترجمهٔ انبوهی اجرا نشده، `content/*/book.json` دست‌نخورده است، و هیچ مدلی هنوز برای پایپ‌لاین انتخاب نشده است.

