# 趣味ごとの話題と選択式の質問
QUESTIONS = {
    "テレビ・映画・動画鑑賞": {"topic": "最近見た作品", "question": "よく見るのはどれですか？", "choices": ["映画", "ドラマ", "YouTube"]},
    "旅行・グルメ": {"topic": "行ってみたい場所", "question": "旅行で一番楽しみなことは何ですか？", "choices": ["食べ物", "景色", "買い物"]},
    "ゲーム": {"topic": "最近遊んだゲーム", "question": "どのジャンルが好きですか？", "choices": ["RPG", "アクション", "パズル"]},
    "スポーツ・筋トレ・運動": {"topic": "やっているスポーツ", "question": "どんな運動が好きですか？", "choices": ["球技", "ランニング", "筋トレ"]},
    "漫画": {"topic": "おすすめの漫画", "question": "どのジャンルをよく読みますか？", "choices": ["バトル", "恋愛", "日常"]},
    "ショッピング": {"topic": "最近買った物", "question": "よく買い物をする場所はどこですか？", "choices": ["お店", "ネット", "両方"]},
    "音楽・ライブ鑑賞": {"topic": "好きな音楽", "question": "どのジャンルが好きですか？", "choices": ["ジャズ", "ロック", "クラシック"]},
    "読書": {"topic": "最近読んだ本", "question": "どんな本をよく読みますか？", "choices": ["小説", "ビジネス書", "技術書"]},
    "スポーツ観戦": {"topic": "応援しているチーム", "question": "よく見るスポーツは何ですか？", "choices": ["野球", "サッカー", "その他"]},
    "プログラミング": {"topic": "最近触った言語","question": "どのプログラミング言語が好きですか？","choices": ["Python", "JavaScript", "Java"],},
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

# 成立したグループのチャンネルに、質問を投稿する
async def send_question(channel, interest_name):
    await channel.send(format_message(interest_name))  # 文章を作って送る



if __name__ == "__main__":
    for name in QUESTIONS:
        print(format_message(name))