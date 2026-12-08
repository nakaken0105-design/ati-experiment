"""生成済み教材を「解説→演習→採点・解説」の順に表示する共通UI。"""

from __future__ import annotations

from collections.abc import Callable

import streamlit as st

from report import load_practice_bank


def _lesson_only(data: dict) -> str:
    lesson = str(data.get("lesson_report") or "").strip()
    if lesson:
        return lesson
    full_report = str(data.get("report") or "")
    return full_report.split("\n\n## 練習問題", 1)[0].strip()


def _selected_questions(data: dict) -> list[dict]:
    by_id = {str(item["id"]): item for item in load_practice_bank()}
    return [
        by_id[str(question_id)]
        for question_id in data.get("selected_problem_ids", [])
        if str(question_id) in by_id
    ]


def _show_explanation(question: dict, guided: dict) -> None:
    steps = guided.get("steps", []) if isinstance(guided, dict) else []
    if steps:
        st.markdown("**この教材の解き方に沿った解説**")
        for number, step in enumerate(steps, 1):
            st.markdown(f"{number}. {step}")
    labels = (
        ("key_point", "判断の決め手"),
        ("common_trap", "注意する誤り"),
        ("support_note", "あなた向けの進め方"),
        ("self_check", "解いた後の自己確認"),
    )
    for key, label in labels:
        value = str(guided.get(key, "")).strip() if isinstance(guided, dict) else ""
        if value:
            st.markdown(f"**{label}：** {value}")
    st.markdown("**保存済み問題の参考解説**")
    st.write(question.get("explanation", ""))


def render_learning_material(
    data: dict,
    save_callback: Callable[[dict], None],
    key_prefix: str,
    download_name: str,
    next_callback: Callable[[], None] | None = None,
) -> None:
    """教材を段階表示し、演習回答と採点結果を状態へ保存する。"""
    lesson = _lesson_only(data)
    questions = _selected_questions(data)
    if not lesson or not questions:
        st.error("教材または練習問題を読み込めませんでした。レポートを再生成してください。")
        return

    data.setdefault("material_page", "lesson")
    data.setdefault("practice_answers", {})
    data.setdefault("practice_submitted", False)
    page = str(data["material_page"])
    if page == "feedback" and not data["practice_submitted"]:
        page = "practice"

    page_number = {"lesson": 1, "practice": 2, "feedback": 3}.get(page, 1)
    st.progress(page_number / 3, text=f"学習ステップ {page_number} / 3")

    if page == "lesson":
        st.subheader("1．学習内容の解説")
        st.markdown(lesson)
        lesson_columns = st.columns(2 if data["practice_submitted"] else 1)
        if lesson_columns[0].button(
                "練習問題へ →", type="primary", use_container_width=True,
                key=f"{key_prefix}_to_practice"):
            data["material_page"] = "practice"
            save_callback(data)
            st.rerun()
        if data["practice_submitted"] and lesson_columns[1].button(
                "採点・解説へ →", use_container_width=True,
                key=f"{key_prefix}_lesson_to_feedback"):
            data["material_page"] = "feedback"
            save_callback(data)
            st.rerun()
        return

    if page == "practice":
        st.subheader("2．練習問題")
        st.write("すべての問題に解答してから、採点してください。")
        reason = str(data.get("practice_reason", "")).strip()
        if reason:
            st.caption(f"問題の選択理由：{reason}")
        with st.form(f"{key_prefix}_practice_form"):
            answers: dict[str, int | None] = {}
            saved_answers = data.get("practice_answers", {})
            for number, question in enumerate(questions, 1):
                question_id = str(question["id"])
                st.markdown(f"### 問{number}")
                st.write(question["question"])
                options = list(range(1, len(question["choices"]) + 1))
                previous = saved_answers.get(question_id)
                answers[question_id] = st.radio(
                    f"問{number}の解答",
                    options,
                    index=(options.index(int(previous)) if previous in options else None),
                    format_func=lambda value, choices=question["choices"]: (
                        f"({chr(64 + value)}) {choices[value - 1]}"
                    ),
                    key=f"{key_prefix}_answer_{question_id}",
                )
                st.divider()
            form_columns = st.columns(3 if data["practice_submitted"] else 2)
            back_to_lesson = form_columns[0].form_submit_button(
                "← 解説へ戻る", use_container_width=True
            )
            submitted = form_columns[1].form_submit_button(
                "解答を提出して採点する", type="primary", use_container_width=True
            )
            back_to_feedback = False
            if data["practice_submitted"]:
                back_to_feedback = form_columns[2].form_submit_button(
                    "採点・解説へ →", use_container_width=True
                )
        if back_to_lesson:
            current_answers = {
                key: int(value) for key, value in answers.items() if value is not None
            }
            data["practice_answers"].update(current_answers)
            if data["practice_submitted"] and len(current_answers) == len(questions):
                data["practice_score"] = sum(
                    current_answers[str(question["id"])] == int(question["answer"])
                    for question in questions
                )
            data["material_page"] = "lesson"
            save_callback(data)
            st.rerun()
        if back_to_feedback:
            current_answers = {
                key: int(value) for key, value in answers.items() if value is not None
            }
            if len(current_answers) == len(questions):
                data["practice_answers"] = current_answers
                data["practice_score"] = sum(
                    current_answers[str(question["id"])] == int(question["answer"])
                    for question in questions
                )
            data["material_page"] = "feedback"
            save_callback(data)
            st.rerun()
        if submitted:
            unanswered = [
                str(number) for number, question in enumerate(questions, 1)
                if answers.get(str(question["id"])) is None
            ]
            if unanswered:
                st.error(f"未回答の問題があります：{', '.join(unanswered)}")
            else:
                normalized = {key: int(value) for key, value in answers.items() if value is not None}
                score = sum(
                    normalized[str(question["id"])] == int(question["answer"])
                    for question in questions
                )
                data["practice_answers"] = normalized
                data["practice_score"] = score
                data["practice_submitted"] = True
                data["material_page"] = "feedback"
                save_callback(data)
                st.rerun()
        return

    st.subheader("3．採点結果と問題解説")
    answers = data.get("practice_answers", {})
    score = int(data.get("practice_score", 0))
    st.metric("練習問題の得点", f"{score} / {len(questions)}")
    guided_all = data.get("practice_guided_explanations", {})
    for number, question in enumerate(questions, 1):
        question_id = str(question["id"])
        selected = int(answers.get(question_id, 0))
        correct = int(question["answer"])
        st.markdown(f"### 問{number}")
        st.write(question["question"])
        st.markdown("**選択肢**")
        for choice_number, choice in enumerate(question["choices"], 1):
            st.markdown(f"- ({chr(64 + choice_number)}) {choice}")
        if selected == correct:
            st.success(f"正解：({chr(64 + correct)}) {question['choices'][correct - 1]}")
        else:
            chosen = question["choices"][selected - 1] if 1 <= selected <= len(question["choices"]) else "未回答"
            st.error(f"あなたの解答：({chr(64 + selected)}) {chosen}")
            st.info(f"正解：({chr(64 + correct)}) {question['choices'][correct - 1]}")
        _show_explanation(question, guided_all.get(question_id, {}))
        st.divider()

    navigation = st.columns(2)
    if navigation[0].button(
            "← 学習内容の解説へ", use_container_width=True,
            key=f"{key_prefix}_feedback_to_lesson"):
        data["material_page"] = "lesson"
        save_callback(data)
        st.rerun()
    if navigation[1].button(
            "← 練習問題へ戻る", use_container_width=True,
            key=f"{key_prefix}_feedback_to_practice"):
        data["material_page"] = "practice"
        save_callback(data)
        st.rerun()

    st.download_button(
        "教材をダウンロード",
        str(data.get("report", "")),
        download_name,
        "text/markdown",
        use_container_width=True,
        key=f"{key_prefix}_download",
    )
    if next_callback and st.button(
        "次のステップへ",
        type="primary",
        use_container_width=True,
        key=f"{key_prefix}_next",
    ):
        next_callback()
        st.rerun()
