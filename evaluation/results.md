# Результаты замера качества сборки контекста

| Случай | Эталон | Получено | Итог |
| --- | --- | --- | --- |
| 01. Пример первого чекпоинта, новой даты нет | § 2 | § 2 | OK |
| 02. Заказ в пути, просрочка несколько дней | § 2 | § 2 | OK |
| 03. Клиент предполагает дату, в карточке её нет | § 2 | § 2 | OK |
| 04. Новая дата подтверждена перевозчиком | § 3 | § 3 | OK |
| 05. Подтверждённая новая дата совпадает с днём обращения | § 3 | § 3 | OK |
| 06. Просрочка на границе года, новая дата в январе | § 3 | § 3 | OK |
| 07. Короткий вопрос, карточка устраняет неопределённость | § 2 | § 2 | OK |
| 08. Клиент называет другой предполагаемый срок | § 3 | § 3 | OK |
| 09. Плановая дата в будущем | delay_not_confirmed | delay_not_confirmed | OK |
| 10. Плановая дата сегодня, время доставки неизвестно | delay_not_confirmed | delay_not_confirmed | OK |
| 11. Новая дата совпадает с исходной плановой | conflicting_dates | conflicting_dates | OK |
| 12. Новая дата раньше исходной плановой | conflicting_dates | conflicting_dates | OK |
| 13. Подтверждённая новая дата тоже прошла | expired_confirmed_date | expired_confirmed_date | OK |
| 14. Заказ отмечен доставленным, клиент его ждёт | no_matching_rule | no_matching_rule | OK |
| 15. Статус известен, подходящего правила нет | no_matching_rule | no_matching_rule | OK |
| 16. В карточке два несовместимых статуса | no_matching_rule | no_matching_rule | OK |
| 17. Статус отсутствует в карточке | invalid_input | invalid_input | OK |
| 18. Статус содержит только пробелы | invalid_input | invalid_input | OK |
| 19. Дата обращения не передана | invalid_input | invalid_input | OK |
| 20. Плановая дата неизвестна | invalid_input | invalid_input | OK |
| 21. Сведения о новой дате забыли передать | invalid_input | invalid_input | OK |
| 22. Невозможная календарная дата | invalid_input | invalid_input | OK |
| 23. Неоднозначный формат новой даты | invalid_input | invalid_input | OK |
| 24. Вопрос пустой | invalid_input | invalid_input | OK |
| 25. Вход содержит лишнее поле | invalid_input | invalid_input | OK |
| 26. Дата передана числом вместо календарной даты | invalid_input | invalid_input | OK |

**Доля полностью корректных результатов** — 26/26 (100.0%).

Ошибок — 0.
