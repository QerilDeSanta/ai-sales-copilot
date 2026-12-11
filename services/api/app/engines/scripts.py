"""Script registry: compiled sales scripts available to call sessions.

`default`  -- the full SaaS discovery call (real work).
`training_*` -- shorter training scenarios for the Training section.

Scripts are compiled once at import time and cached; `get_script(id)` falls
back to the default script for unknown ids so a stale client never breaks.
"""

from __future__ import annotations

from app.engines.script_engine import compile_script
from app.models.domain import CompiledScript

DEFAULT_SCRIPT_RAW = {
    "script_id": "default",
    "name": "Звонок по SaaS: выявление потребностей",
    "version": "2.0.0",
    "entry_node": "opening_1",
    "nodes": [
        # -- greeting --
        {
            "id": "opening_1",
            "type": "opening",
            "title": "Приветствие и повестка",
            "body": "Поприветствуйте, представьтесь, озвучьте повестку встречи.",
            "outgoing_edges": ["e_open_smb", "e_open_ent", "e_open_qual"],
            "knowledge_categories": [],
        },
        # -- discovery: branch by company profile --
        {
            "id": "disc_smb",
            "type": "discovery",
            "title": "Выявление потребностей: малый отдел",
            "body": "Уточните размер команды и текущий процесс продаж.",
            "outgoing_edges": ["e_dsmb_pains_price", "e_dsmb_pains_process"],
            "knowledge_categories": ["discovery"],
        },
        {
            "id": "disc_ent",
            "type": "discovery",
            "title": "Выявление потребностей: крупная компания",
            "body": "Выясните роли ЛПР и цикл согласований.",
            "outgoing_edges": [
                "e_dent_pains_process",
                "e_dent_pains_tools",
                "e_dent_pains_authority",
            ],
            "knowledge_categories": ["discovery", "playbook"],
        },
        {
            "id": "disc_qual",
            "type": "discovery",
            "title": "Квалификация лида",
            "body": "Бюджет, сроки, кто принимает решение.",
            "outgoing_edges": [
                "e_qual_pains_tools",
                "e_qual_obj_timing",
                "e_qual_pains_price",
            ],
            "knowledge_categories": ["discovery"],
        },
        # -- pains: three tracks --
        {
            "id": "pains_price",
            "type": "discovery",
            "title": "Боль: стоимость процесса",
            "body": "Посчитайте стоимость каждого потерянного лида вместе с клиентом.",
            "outgoing_edges": ["e_pp_pitch_smb", "e_pp_obj_price"],
            "knowledge_categories": ["pricing", "objections"],
        },
        {
            "id": "pains_process",
            "type": "discovery",
            "title": "Боль: долгий цикл сделки",
            "body": "Уточните, где именно цикл застревает: согласования или брифы.",
            "outgoing_edges": [
                "e_pcp_pitch_smb",
                "e_pcp_pitch_ent",
                "e_pcp_obj_timing",
            ],
            "knowledge_categories": ["playbook"],
        },
        {
            "id": "pains_tools",
            "type": "discovery",
            "title": "Боль: инструменты не интегрированы",
            "body": "Какие CRM и таблицы используются сейчас? Что не стыкуется?",
            "outgoing_edges": ["e_pt_pitch_ent", "e_pt_obj_need", "e_pt_demo"],
            "knowledge_categories": ["faq"],
        },
        # -- pitch: two tracks --
        {
            "id": "pitch_smb",
            "type": "pitch",
            "title": "Презентация: тарифы Starter/Team",
            "body": "Свяжите тарифы Starter и Team с озвученной болью. Team: 12000 руб/мес до 5 человек.",
            "outgoing_edges": ["e_ps_demo", "e_ps_obj_price", "e_ps_obj_need"],
            "knowledge_categories": ["pricing", "products", "faq"],
        },
        {
            "id": "pitch_ent",
            "type": "pitch",
            "title": "Презентация: тариф Enterprise",
            "body": "Приватный контур, SLA 99.9, кастомные скрипты. От 40000 руб/мес.",
            "outgoing_edges": ["e_pe_demo", "e_pe_obj_authority", "e_pe_obj_timing"],
            "knowledge_categories": ["pricing", "products"],
        },
        # -- demo --
        {
            "id": "demo_20",
            "type": "pitch",
            "title": "Демонстрация: 20 минут",
            "body": "5 минут бриф, 10 минут живой сценарий клиента, 5 минут вопросы. Хотите в четверг?",
            "outgoing_edges": [
                "e_d20_close_demo",
                "e_d20_close_trial",
                "e_d20_obj_timing",
            ],
            "knowledge_categories": ["playbook", "faq"],
        },
        # -- objections: 4 types, each with response --
        {
            "id": "obj_price",
            "type": "objection",
            "title": "Возражение: дорого",
            "body": "Сравните с ценностью: стоимость одного потерянного лида.",
            "outgoing_edges": ["e_op_price_resp", "e_op_end"],
            "knowledge_categories": ["objections", "pricing"],
        },
        {
            "id": "obj_authority",
            "type": "objection",
            "title": "Возражение: решает руководство",
            "body": "Предложите одностраничный бриф для финансового директора.",
            "outgoing_edges": ["e_oa_price_resp", "e_oa_close_quote"],
            "knowledge_categories": ["objections"],
        },
        {
            "id": "obj_timing",
            "type": "objection",
            "title": "Возражение: не сейчас",
            "body": "Зафиксируйте интерес письменно и цену на следующий квартал.",
            "outgoing_edges": ["e_ot_timing_resp", "e_ot_close_trial"],
            "knowledge_categories": ["objections"],
        },
        {
            "id": "obj_need",
            "type": "objection",
            "title": "Возражение: и так работает",
            "body": "Предложите бесплатный аудит процесса: 30 минут, три узких места.",
            "outgoing_edges": ["e_on_need_resp", "e_on_close_demo"],
            "knowledge_categories": ["objections"],
        },
        # -- objection responses (bridge back or forward) --
        {
            "id": "resp_price",
            "type": "objection",
            "title": "Ответ: расчёт экономии",
            "body": "Покажите расчёт: 2 потерянных лида в неделю = 8 сделок в квартал.",
            "outgoing_edges": ["e_rp_close_trial", "e_rp_pitch_smb", "e_rp_pitch_ent"],
            "knowledge_categories": ["pricing", "objections"],
        },
        {
            "id": "resp_timing",
            "type": "objection",
            "title": "Ответ: план на квартал",
            "body": "Согласуйте полный старт через 6 недель с фиксацией цены.",
            "outgoing_edges": ["e_rt_close_demo", "e_rt_back_pitch"],
            "knowledge_categories": ["objections"],
        },
        {
            "id": "resp_need",
            "type": "objection",
            "title": "Ответ: аудит как компромисс",
            "body": "Аудит бесплатен и ни к чему не обязывает. Записываем на завтра?",
            "outgoing_edges": ["e_rn_close_demo", "e_rn_back_disc"],
            "knowledge_categories": ["objections"],
        },
        # -- closes --
        {
            "id": "close_demo",
            "type": "close",
            "title": "Закрытие: демо в календарь",
            "body": "Поставьте демо в календарь прямо на звонке, пришлите приглашение.",
            "outgoing_edges": [],
            "knowledge_categories": [],
        },
        {
            "id": "close_trial",
            "type": "close",
            "title": "Закрытие: 14 дней бесплатно",
            "body": "Пробный период без карты, онбординг за 30 минут.",
            "outgoing_edges": [],
            "knowledge_categories": [],
        },
        {
            "id": "close_quote",
            "type": "close",
            "title": "Закрытие: счёт и бриф ЛПР",
            "body": "Отправьте расчёт и бриф руководителю, зафиксируйте дату возврата.",
            "outgoing_edges": [],
            "knowledge_categories": [],
        },
    ],
    "edges": [
        {
            "id": "e_open_smb",
            "from_node": "opening_1",
            "to_node": "disc_smb",
            "condition": "команда до 5 человек",
        },
        {
            "id": "e_open_ent",
            "from_node": "opening_1",
            "to_node": "disc_ent",
            "condition": "команда от 20 человек",
        },
        {
            "id": "e_open_qual",
            "from_node": "opening_1",
            "to_node": "disc_qual",
            "condition": "профиль не ясен",
        },
        {
            "id": "e_dsmb_pains_price",
            "from_node": "disc_smb",
            "to_node": "pains_price",
            "condition": "жалоба на стоимость",
        },
        {
            "id": "e_dsmb_pains_process",
            "from_node": "disc_smb",
            "to_node": "pains_process",
            "condition": "долгий цикл сделки",
        },
        {
            "id": "e_dent_pains_process",
            "from_node": "disc_ent",
            "to_node": "pains_process",
            "condition": "медленные согласования",
        },
        {
            "id": "e_dent_pains_tools",
            "from_node": "disc_ent",
            "to_node": "pains_tools",
            "condition": "инструменты не связаны",
        },
        {
            "id": "e_dent_pains_authority",
            "from_node": "disc_ent",
            "to_node": "obj_authority",
            "condition": "участвует финдиректор",
        },
        {
            "id": "e_qual_pains_tools",
            "from_node": "disc_qual",
            "to_node": "pains_tools",
            "condition": "разрозненные системы",
        },
        {
            "id": "e_qual_obj_timing",
            "from_node": "disc_qual",
            "to_node": "obj_timing",
            "condition": "нет бюджета сейчас",
        },
        {
            "id": "e_qual_pains_price",
            "from_node": "disc_qual",
            "to_node": "pains_price",
            "condition": "фокус на стоимости",
        },
        {
            "id": "e_pp_pitch_smb",
            "from_node": "pains_price",
            "to_node": "pitch_smb",
            "condition": "есть интерес",
        },
        {
            "id": "e_pp_obj_price",
            "from_node": "pains_price",
            "to_node": "obj_price",
            "condition": "слишком дорого",
        },
        {
            "id": "e_pcp_pitch_smb",
            "from_node": "pains_process",
            "to_node": "pitch_smb",
            "condition": "команда небольшая",
        },
        {
            "id": "e_pcp_pitch_ent",
            "from_node": "pains_process",
            "to_node": "pitch_ent",
            "condition": "команда большая",
        },
        {
            "id": "e_pcp_obj_timing",
            "from_node": "pains_process",
            "to_node": "obj_timing",
            "condition": "долгие согласования",
        },
        {
            "id": "e_pt_pitch_ent",
            "from_node": "pains_tools",
            "to_node": "pitch_ent",
            "condition": "важны интеграции",
        },
        {
            "id": "e_pt_obj_need",
            "from_node": "pains_tools",
            "to_node": "obj_need",
            "condition": "и так работает",
        },
        {
            "id": "e_pt_demo",
            "from_node": "pains_tools",
            "to_node": "demo_20",
            "condition": "хочет посмотреть",
        },
        {
            "id": "e_ps_demo",
            "from_node": "pitch_smb",
            "to_node": "demo_20",
            "condition": "интерес подтверждён",
        },
        {
            "id": "e_ps_obj_price",
            "from_node": "pitch_smb",
            "to_node": "obj_price",
            "condition": "возражение по цене",
        },
        {
            "id": "e_ps_obj_need",
            "from_node": "pitch_smb",
            "to_node": "obj_need",
            "condition": "нет потребности",
        },
        {
            "id": "e_pe_demo",
            "from_node": "pitch_ent",
            "to_node": "demo_20",
            "condition": "интерес подтверждён",
        },
        {
            "id": "e_pe_obj_authority",
            "from_node": "pitch_ent",
            "to_node": "obj_authority",
            "condition": "нужно согласование",
        },
        {
            "id": "e_pe_obj_timing",
            "from_node": "pitch_ent",
            "to_node": "obj_timing",
            "condition": "следующий квартал",
        },
        {
            "id": "e_d20_close_demo",
            "from_node": "demo_20",
            "to_node": "close_demo",
            "condition": "демо согласовано",
        },
        {
            "id": "e_d20_close_trial",
            "from_node": "demo_20",
            "to_node": "close_trial",
            "condition": "без демо, пробный период",
        },
        {
            "id": "e_d20_obj_timing",
            "from_node": "demo_20",
            "to_node": "obj_timing",
            "condition": "нет времени",
        },
        {
            "id": "e_op_price_resp",
            "from_node": "obj_price",
            "to_node": "resp_price",
            "condition": "возражение озвучено",
        },
        {
            "id": "e_op_end",
            "from_node": "obj_price",
            "to_node": "close_quote",
            "condition": "категоричный отказ",
        },
        {
            "id": "e_oa_price_resp",
            "from_node": "obj_authority",
            "to_node": "resp_price",
            "condition": "нужен расчёт окупаемости",
        },
        {
            "id": "e_oa_close_quote",
            "from_node": "obj_authority",
            "to_node": "close_quote",
            "condition": "бриф согласован",
        },
        {
            "id": "e_ot_timing_resp",
            "from_node": "obj_timing",
            "to_node": "resp_timing",
            "condition": "возражение озвучено",
        },
        {
            "id": "e_ot_close_trial",
            "from_node": "obj_timing",
            "to_node": "close_trial",
            "condition": "готов вернуться позже",
        },
        {
            "id": "e_on_need_resp",
            "from_node": "obj_need",
            "to_node": "resp_need",
            "condition": "возражение озвучено",
        },
        {
            "id": "e_on_close_demo",
            "from_node": "obj_need",
            "to_node": "close_demo",
            "condition": "проявил интерес",
        },
        {
            "id": "e_rp_close_trial",
            "from_node": "resp_price",
            "to_node": "close_trial",
            "condition": "убедили",
        },
        {
            "id": "e_rp_pitch_smb",
            "from_node": "resp_price",
            "to_node": "pitch_smb",
            "condition": "вернуться к малым тарифам",
        },
        {
            "id": "e_rp_pitch_ent",
            "from_node": "resp_price",
            "to_node": "pitch_ent",
            "condition": "вернуться к корпоративу",
        },
        {
            "id": "e_rt_close_demo",
            "from_node": "resp_timing",
            "to_node": "close_demo",
            "condition": "дата зафиксирована",
        },
        {
            "id": "e_rt_back_pitch",
            "from_node": "resp_timing",
            "to_node": "pitch_ent",
            "condition": "остались вопросы",
        },
        {
            "id": "e_rn_close_demo",
            "from_node": "resp_need",
            "to_node": "close_demo",
            "condition": "аудит согласован",
        },
        {
            "id": "e_rn_back_disc",
            "from_node": "resp_need",
            "to_node": "disc_smb",
            "condition": "повторное выявление",
        },
    ],
}


TRAINING_PRICE_RAW = {
    "script_id": "training_price",
    "name": "Тренировка: работа с возражением «дорого»",
    "version": "1.0.0",
    "entry_node": "t_open",
    "nodes": [
        {
            "id": "t_open",
            "type": "opening",
            "title": "Начало разговора",
            "body": "Поздоровайтесь и уточните, с кем говорите и какой вопрос беспокоит.",
            "outgoing_edges": ["t_open_disc"],
            "knowledge_categories": [],
        },
        {
            "id": "t_open_disc",
            "type": "discovery",
            "title": "Клиент говорит: «дорого»",
            "body": "Не спорьте. Уточните: «Дорого по сравнению с чем?» — выясните точку сравнения.",
            "outgoing_edges": ["t_disc_resp", "t_disc_fail"],
            "knowledge_categories": ["objections", "pricing"],
        },
        {
            "id": "t_disc_resp",
            "type": "objection",
            "title": "Ответ через ценность",
            "body": "Переведите цену в ценность: посчитайте потерю от нерешённой проблемы.",
            "outgoing_edges": ["t_resp_close"],
            "knowledge_categories": ["objections", "pricing"],
        },
        {
            "id": "t_disc_fail",
            "type": "objection",
            "title": "Типичная ошибка",
            "body": "Не давайте скидку сразу — это обесценивает продукт. Вернитесь к ценности.",
            "outgoing_edges": ["t_open_disc"],
            "knowledge_categories": ["objections"],
        },
        {
            "id": "t_resp_close",
            "type": "close",
            "title": "Закрытие",
            "body": "Предложите следующий шаг: демо, расчёт или пробный период.",
            "outgoing_edges": [],
            "knowledge_categories": [],
        },
    ],
    "edges": [
        {
            "id": "t_open_disc",
            "from_node": "t_open",
            "to_node": "t_open_disc",
            "condition": None,
        },
        {
            "id": "t_disc_resp",
            "from_node": "t_open_disc",
            "to_node": "t_disc_resp",
            "condition": "клиент дал точку сравнения",
        },
        {
            "id": "t_disc_fail",
            "from_node": "t_open_disc",
            "to_node": "t_disc_fail",
            "condition": "менеджер начал спорить",
        },
        {
            "id": "t_resp_close",
            "from_node": "t_disc_resp",
            "to_node": "t_resp_close",
            "condition": "ценность принята",
        },
    ],
}


TRAINING_DISCOVERY_RAW = {
    "script_id": "training_discovery",
    "name": "Тренировка: выявление потребностей",
    "version": "1.0.0",
    "entry_node": "d_open",
    "nodes": [
        {
            "id": "d_open",
            "type": "opening",
            "title": "Установление контакта",
            "body": "Представьтесь, договоритесь о времени разговора (2-3 минуты).",
            "outgoing_edges": ["d_open_q"],
            "knowledge_categories": [],
        },
        {
            "id": "d_open_q",
            "type": "discovery",
            "title": "Открытый вопрос",
            "body": "Задайте открытый вопрос о текущем процессе, не предлагая решение.",
            "outgoing_edges": ["d_q_deep", "d_q_closed_err"],
            "knowledge_categories": ["discovery"],
        },
        {
            "id": "d_q_deep",
            "type": "discovery",
            "title": "Углубление (по SPIN)",
            "body": "Задайте уточняющий вопрос: «Что происходит, когда это затягивается?»",
            "outgoing_edges": ["d_q_impact"],
            "knowledge_categories": ["discovery", "playbook"],
        },
        {
            "id": "d_q_closed_err",
            "type": "objection",
            "title": "Ошибка: закрытый вопрос",
            "body": "Закрытые вопросы («У вас есть CRM?») дают мало информации. Переформулируйте открыто.",
            "outgoing_edges": ["d_open_q"],
            "knowledge_categories": ["discovery"],
        },
        {
            "id": "d_q_impact",
            "type": "discovery",
            "title": "Вопрос о последствиях",
            "body": "Выясните цену проблемы: время, деньги, нервы команды.",
            "outgoing_edges": ["d_close"],
            "knowledge_categories": ["discovery"],
        },
        {
            "id": "d_close",
            "type": "close",
            "title": "Резюме и следующий шаг",
            "body": "Перескажите услышанное и предложите конкретный следующий шаг.",
            "outgoing_edges": [],
            "knowledge_categories": [],
        },
    ],
    "edges": [
        {
            "id": "d_open_q",
            "from_node": "d_open",
            "to_node": "d_open_q",
            "condition": None,
        },
        {
            "id": "d_q_deep",
            "from_node": "d_open_q",
            "to_node": "d_q_deep",
            "condition": "открытый вопрос задан",
        },
        {
            "id": "d_q_closed_err",
            "from_node": "d_open_q",
            "to_node": "d_q_closed_err",
            "condition": "закрытый вопрос",
        },
        {
            "id": "d_q_impact",
            "from_node": "d_q_deep",
            "to_node": "d_q_impact",
            "condition": "контекст раскрыт",
        },
        {
            "id": "d_close",
            "from_node": "d_q_impact",
            "to_node": "d_close",
            "condition": "боль выявлена",
        },
    ],
}


TRAINING_CLOSE_RAW = {
    "script_id": "training_close",
    "name": "Тренировка: закрытие сделки",
    "version": "1.0.0",
    "entry_node": "c_open",
    "nodes": [
        {
            "id": "c_open",
            "type": "opening",
            "title": "Проверка готовности",
            "body": "Убедитесь, что клиент готов двигаться дальше: «Что осталось решить?»",
            "outgoing_edges": ["c_open_close"],
            "knowledge_categories": [],
        },
        {
            "id": "c_open_close",
            "type": "close",
            "title": "Прямое закрытие",
            "body": "Задайте прямой вопрос о следующем шаге: «Давайте оформим пробный период?»",
            "outgoing_edges": ["c_close_obj", "c_close_done"],
            "knowledge_categories": ["playbook"],
        },
        {
            "id": "c_close_obj",
            "type": "objection",
            "title": "Возражение на закрытии",
            "body": "Отработайте возражение и вернитесь к закрытию (не отступайте).",
            "outgoing_edges": ["c_obj_close"],
            "knowledge_categories": ["objections"],
        },
        {
            "id": "c_obj_close",
            "type": "close",
            "title": "Повторное закрытие",
            "body": "После отработки возражения снова предложите конкретный шаг с датой.",
            "outgoing_edges": ["c_close_done"],
            "knowledge_categories": ["objections"],
        },
        {
            "id": "c_close_done",
            "type": "close",
            "title": "Сделка закрыта",
            "body": "Зафиксируйте договорённость, отправьте приглашение/счёт, поблагодарите.",
            "outgoing_edges": [],
            "knowledge_categories": [],
        },
    ],
    "edges": [
        {
            "id": "c_open_close",
            "from_node": "c_open",
            "to_node": "c_open_close",
            "condition": None,
        },
        {
            "id": "c_close_obj",
            "from_node": "c_open_close",
            "to_node": "c_close_obj",
            "condition": "возражение",
        },
        {
            "id": "c_close_done",
            "from_node": "c_open_close",
            "to_node": "c_close_done",
            "condition": "согласие",
        },
        {
            "id": "c_obj_close",
            "from_node": "c_close_obj",
            "to_node": "c_obj_close",
            "condition": "возражение отработано",
        },
        {
            "id": "c_close_done",
            "from_node": "c_obj_close",
            "to_node": "c_close_done",
            "condition": "согласие",
        },
    ],
}


_RAW_SCRIPTS = {
    DEFAULT_SCRIPT_RAW["script_id"]: DEFAULT_SCRIPT_RAW,
    TRAINING_PRICE_RAW["script_id"]: TRAINING_PRICE_RAW,
    TRAINING_DISCOVERY_RAW["script_id"]: TRAINING_DISCOVERY_RAW,
    TRAINING_CLOSE_RAW["script_id"]: TRAINING_CLOSE_RAW,
}

_COMPILED: dict[str, CompiledScript] = {}


def get_script(script_id: str | None = None) -> CompiledScript:
    """Return a compiled script; unknown ids fall back to the default."""
    key = script_id or "default"
    if key not in _RAW_SCRIPTS:
        key = "default"
    if key not in _COMPILED:
        _COMPILED[key] = compile_script(_RAW_SCRIPTS[key])
    return _COMPILED[key]


def list_scripts() -> list[dict]:
    """Metadata for the training/scripts picker."""
    out: list[dict] = []
    for sid, raw in _RAW_SCRIPTS.items():
        out.append(
            {
                "script_id": sid,
                "name": raw["name"],
                "version": raw["version"],
                "is_training": sid.startswith("training_"),
                "node_count": len(raw["nodes"]),
            }
        )
    return out
