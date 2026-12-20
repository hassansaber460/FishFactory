# دليل تدريب وتطوير FishFactory AI

## البنية التنظيمية
- `assistant/knowledge/domain_kb.json`: قاعدة المعرفة الرسمية المستخرجة من موديلات وخدمات FishFactory الفعلية (المجالات، الفروق المصطلحية، قواعد العمل، الصلاحيات).
- `assistant/knowledge/intent_entity_schema.json`: المخطط المعتمد للنيات والكيانات وأنواع التقارير وحالات التنفيذ.
- `assistant/knowledge/response_policy.md`: سياسة الرد والسلوك والالتزام بعدم اختراع البيانات.
- `assistant/datasets/training_dataset_v1.jsonl`: مجموعة بيانات التدريب متعددة اللغات واللهجات (عامية مصرية، فصحى، إنجليزي، مختلط، أخطاء إملائية).
- `assistant/datasets/multiturn_dataset_v1.jsonl`: سيناريوهات محادثة متعددة الأدوار لاختبار حفظ السياق والتصحيح وحل التوضيحات.
- `assistant/datasets/evaluation_regression_v1.jsonl`: مجموعة اختبارات انحدار حساسة (جدولة التقارير، منع الاستبدال الصامت لـ `ALL`، الأمان، الصلاحيات).
- `assistant/services/knowledge_retriever.py`: مسترجع معرفة خفيف ومجاني يختار فقط أهم قواعد المجال المرتبطة بسؤال المستخدم لتغذية Ollama بدون إرسال قاعدة البيانات أو الـ KB بالكامل.

## كيفية إضافة ميزة أو مجال جديد
1. تحقق من الموديل والـ URL الفعلي في تطبيق Django المختص.
2. أضف مدخلاً جديداً إلى `assistant/knowledge/domain_kb.json` مع `keywords` و`terminology_distinctions` و`business_rules`.
3. إن كانت هناك أداة قراءة فقط جديدة، أضفها في `assistant/services/taxonomy.py` و`assistant/services/db_queries.py`.
4. أضف أمثلة تدريبية حقيقية (20 مثالاً على الأقل بصياغات مختلفة) إلى `training_dataset_v1.jsonl` (أو عبر لوحة Django Admin في `TrainingExample`).
5. أضف حالات انحدار إلى `evaluation_regression_v1.jsonl`.

## مراجعة التفاعلات الفاشلة والتعلم المستمر
- أي رسالة غير محسومة (`CLARIFICATION` بدون خيارات واضحة) أو محظورة أمنياً تُسجّل في `FailedInteractionLog` **دون تعلم تلقائي**.
- يمكن للمشرف العام من لوحة Django Admin مراجعة السجلات وتصحيحها وترقيتها بضغطة زر إلى `TrainingExample` (`PENDING_REVIEW`) ثم اعتمادها (`APPROVED`).

## تشغيل التقييم (للقراءة فقط)
```bash
python manage.py evaluate_assistant
python manage.py evaluate_assistant --json
```
*(لا يُعدّل أي جدول أعمال ولا يُرسل إشعارات حقيقية.)*
