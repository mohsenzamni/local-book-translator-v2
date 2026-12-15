# تغییرات ترجمه بازه‌ای و درج تصاویر

این بسته شامل فایل‌های جایگزین برای پروژه `local-book-translator-v2` است.

## فایل‌ها

فایل‌های زیر را در پروژه جایگزین کنید:

- `src/book_translator/parser.py`
- `src/book_translator/pipeline.py`
- `src/book_translator/pdf_writer.py`
- `src/book_translator/translator.py`
- `src/book_translator/cli.py`

چهار فایل اول منطق استخراج صفحه/تصویر، کش، درج تصویر و حفظ شناسه‌های تصویر را تغییر می‌دهند. `cli.py` نسخه کامل CLI با فرمان `translate` است؛ چون فایل اصلی `cli.py` در مجموعه فایل‌های ارسالی برای بررسی نبود، این نسخه فقط فرمان ترجمه را تعریف می‌کند. اگر CLI فعلی فرمان‌های دیگری هم دارد، قبل از جایگزینی کامل باید آن‌ها را با این نسخه ادغام کنیم.

## اجرا

در PowerShell:

```powershell
cd E:\git\local-book-translator-v2
.\.venv\Scripts\Activate.ps1

# ترجمه صفحات 20 تا 30 فایل PDF (شماره‌گذاری از 1)
book-translator translate .\input\ai-engineering.pdf --from-page 20 --to-page 30

# ترجمه صفحات 31 تا 40
book-translator translate .\input\ai-engineering.pdf --from-page 31 --to-page 40

# ترجمه کل کتاب
book-translator translate .\input\ai-engineering.pdf

# اجبار به ترجمه مجدد همین بازه و نادیده گرفتن کش
book-translator translate .\input\ai-engineering.pdf --from-page 20 --to-page 30 --force
```

گزینه قدیمی `--max-pages 2` هم برای سازگاری حفظ شده و معادل صفحات 1 تا 2 است.

## خروجی و فایل‌های کمکی

- PDF نهایی در پوشه `output` ساخته می‌شود.
- تصاویر استخراج‌شده و `manifest.json` در `data/images/<document-id>` ذخیره می‌شوند.
- کش ترجمه در SQLite باقی می‌ماند و برای هر بازه صفحه، شناسه سند مستقل دارد.
- تکرار اجرای همان بازه، در صورت یکسان بودن متن استخراج‌شده، از ترجمه‌های ذخیره‌شده استفاده می‌کند.

اگر اجرای بازه‌ای باز از صفحه‌ای به بعد (مثلاً `--from-page 20` بدون `--to-page`) به خطای نبودن `pypdf` خورد، یک بار اجرا کنید:

```powershell
pip install pypdf
```

## نکته مهم درباره تصاویر

Docling تصویرهای تشخیص‌داده‌شده به‌عنوان `PictureItem` را استخراج می‌کند. جدول‌هایی که به‌صورت ساختار متنی تشخیص داده شوند، همچنان با رندر جدول HTML نمایش داده می‌شوند؛ این تغییر آن‌ها را به تصویر تبدیل نمی‌کند. جای‌گذاری تصاویر با توکن‌های `[[[IMAGE_000001]]]` انجام می‌شود و مترجم در prompt ملزم شده این توکن‌ها را دقیقاً حفظ کند.

## بررسی اولیه

ابتدا فقط یک بازه کوچک را اجرا کنید:

```powershell
book-translator translate .\input\ai-engineering.pdf --from-page 20 --to-page 22
```

بعد این موارد را بررسی کنید:

1. PDF فقط محتوای صفحات 20 تا 22 را داشته باشد.
2. تصاویر در میان متن و نزدیک جایگاه اصلی‌شان دیده شوند.
3. فایل `output/<نام>-pages-20-22-fa.html` کنار PDF ساخته شده باشد؛ این فایل برای بررسی سریع محل تصاویر و متن مفید است.
4. در اجرای دوم همان دستور، شمار درخواست‌های ترجمه باید به‌دلیل کش‌شدن متن به صفر برسد، مگر اینکه خروجی استخراج‌شده تغییر کرده باشد.
