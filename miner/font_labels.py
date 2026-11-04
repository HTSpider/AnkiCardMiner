"""The correct text of each test screenshot, read by eye. "/" marks a new line on screen."""

LINE_A = "「ここは/【コトノハのむら】です"
LINE_B = "「ねえねえカナエちゃんて/ハイダちゃんだけの/コトダマなんでしょ？"
PREFIX = "3DSnickerStream-2026-11-01_"

# The first 7 lines, used as the starting font in the blind test.
FIRST_SET = {
    PREFIX + "16-14-45.png": LINE_A,
    "3DSnickerStream_AvcelOcJxT.png": LINE_A,
    PREFIX + "16-15-16.png": LINE_B,
    "3DSnickerStream_wlXBlgvZGU.png": LINE_B,
    PREFIX + "16-19-37.png": "カナエ/「そーだよ",
    PREFIX + "16-19-39.png": "オレはモリビトをまもる/コトダマだからな",
    PREFIX + "16-19-42.png": "「いいなあなかよしで♥",
    PREFIX + "16-19-54.png": "「『セーブ』はこまめに/したほうがいいぞ",
    PREFIX + "16-19-56.png": "バトルにじしんがなかったら/まず『セーブ』だな",
}

SECOND_SET = {
    PREFIX + "16-29-27.png": "「あのせきひにさわるとね/からだがぽわっとあったかく/なるんだよ",
    PREFIX + "16-29-33.png": "レン/「あ、ハイダー",
    PREFIX + "16-29-35.png": "レン/「これからでしょ？/モリビトのしけん",
    PREFIX + "16-29-36.png": "ハイダならぜったい/ごうかくするよ！/がんばってねー！",
    PREFIX + "16-29-38.png": "レン/「タチバナせんせいが/なかでまってるよ",
    PREFIX + "16-29-47.png": LINE_A,
    PREFIX + "16-29-58.png": "「こんにちはハイダさま/きょうがモリビトのしけん/でしたよね？",
    PREFIX + "16-30-00.png": "「モリビトはこのテンガイを/まもる、だいじなやくめを/もってます",
    PREFIX + "16-30-01.png": "わたしはハイダさまなら/だいじょうぶだとおもっています",
    PREFIX + "16-30-03.png": "ハイダさまは/ひとにもコトダマにも/おやさしいですから",
    PREFIX + "16-30-06.png": "ニシシギ/「ウシとコトバトル？",
    PREFIX + "16-30-07.png": "モリビトのしけんに/ごうかくしたら/またおいで",
}

ALL_LABELS = {**FIRST_SET, **SECOND_SET}

# A battle's dialogue box: four lines of text, with a character's portrait on the left.
BATTLE_IMAGE = "battle_four_lines.png"
BATTLE_TEXT = "バトルでは『コトダマ』を/つかってたたかうのだ/では、おまえのコトダマを/みてみよう"

# Another battle box, with digits. The dots after だが are too faint to read.
NUMBER_IMAGE = "battle_with_number.png"
NUMBER_TEXT = "これはれんしゅうようの/『コトダマ』だが/いまおまえはこの20コの/コトダマを【そうび】している"
