# 趣味ごとの話題と選択式の質問
QUESTIONS = {
    "ゲーム": {
        "topic": "最近遊んだゲーム",
        "question": "どのジャンルが好きですか？",
        "choices": ["RPG", "アクション", "パズル"],
    },
        "音楽": {
        "topic": "どんな音楽が好きですか？",
        "question": "どのジャンルが好きですか？",
        "choices": ["Jazz", "ロック", "クラシック"],
    },
}

# 登録されていない趣味の時に使う
DEFAULT = {
    "topic": "最近楽しかったこと",
    "question": "休みの日は何をすることが多いですか？",
    "choices": ["家でゆっくり", "出かける", "友達と遊ぶ"],
}


# 趣味名を受け取り、話題・質問・選択肢の辞書を返す
def get_question(interest_name):
    return QUESTIONS.get(interest_name, DEFAULT)

# 投稿する文章を作る
def format_message(interest_name):
    data = get_question(interest_name)
    text = f"共通の趣味：{interest_name}\n"
    text += f"話題：{data['topic']}\n"
    text += f"質問：{data['question']}\n"

    for number, choice in enumerate(data["choices"], start=1):
        text += f"{number}. {choice}\n"

    return text



if __name__ == "__main__":
    print(format_message("釣り"))