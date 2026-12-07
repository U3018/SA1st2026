import atexit
import ctypes
import ctypes.util
import math
import os
import random
import struct
import sys
import tempfile
import time
import tkinter as tk
import wave
import tkinter.font as tkfont

# winsound は Windows 専用です。ほかのOSでもゲームが起動できるよう、
# 利用できない場合は Tkinter のシステムベルを効果音の代わりに使います。
try:
    import winsound
except ImportError:
    winsound = None


# 画面やゲームの速さを調整する設定値です。
# 表示サイズ、丸太の位置・大きさ、ナイフの速度を変えたいときはここを編集します。
WIDTH = 900
HEIGHT = 700
CENTER_X = WIDTH // 2
CENTER_Y = 315
LOG_RADIUS = 82
START_TIP_Y = 548
THROW_SPEED = 820
TARGET_ANGLE = math.pi / 2  # 投げる先の角度。画面では真下を表します。

# 表示言語。"ja"（日本語）か "en"（英語）を指定します。
LANG = "ja"

# 画面に表示する文字列をまとめた辞書です。翻訳を直したいときはここだけ編集します。
TEXTS = {
    "ja": {
        "window_title": "ナイフ・オービット",
        "header_sub": "アーケード  /  タイミングゲーム",
        "header_title": "ナイフ・オービット",
        "level": "レベル  {level:02d}",
        "spin_speed": "回転速度  {speed:.2f}",
        "knives": "ナイフ  {count}",
        "score": "スコア  {score:04d}",
        "best_level": "最高記録 {score:04d}　レベル {level:02d}",
        "final_score": "今回のスコア  {score:04d}",
        "session_best": "起動中の最高記録  {score:04d}",
        "controls": "スペース / クリック  投げる     •     R  やり直し",
        "gameover_title": "ゲームオーバー",
        "gameover_message": "Rキーでもう一度挑戦",
        "levelup_title": "レベルクリア！",
        "levelup_message": "レベル {next_level} に進みます",
    },
    "en": {
        "window_title": "Knife Orbit",
        "header_sub": "ARCADE  /  TIMING GAME",
        "header_title": "KNIFE ORBIT",
        "level": "LEVEL  {level:02d}",
        "spin_speed": "SPIN SPEED  {speed:.2f}",
        "knives": "KNIVES  {count}",
        "score": "SCORE  {score:04d}",
        "best_level": "BEST {score:04d}     LEVEL {level:02d}",
        "final_score": "FINAL SCORE  {score:04d}",
        "session_best": "SESSION BEST  {score:04d}",
        "controls": "SPACE / CLICK  THROW     •     R  RESTART",
        "gameover_title": "GAME OVER",
        "gameover_message": "Press R to try again",
        "levelup_title": "LEVEL CLEAR",
        "levelup_message": "Get ready for level {next_level}",
    },
}

def t(key, **kwargs):
    """現在の言語 LANG に合わせた文字列を返す。{} の部分は kwargs で埋める。"""
    return TEXTS[LANG][key].format(**kwargs)


def create_wav_file(kind, sample_rate=44100):
    """効果音を簡単な波形で作り、一時WAVファイルのパスを返す。"""
    file_descriptor, path = tempfile.mkstemp(suffix=f"_{kind}.wav")
    os.close(file_descriptor)

    # 終了時に一時ファイルを削除します。削除できない場合も終了処理を止めません。
    def remove_file():
        try:
            os.remove(path)
        except OSError:
            pass

    atexit.register(remove_file)

    with wave.open(path, "wb") as wav_file:
        wav_file.setnchannels(1)  # モノラル
        wav_file.setsampwidth(2)  # 16ビット音声
        wav_file.setframerate(sample_rate)

        frames = bytearray()

        if kind == "throw":
            # 投げ始めの短い風切り音。ランダムな成分を加えてノイズらしくします。
            duration = 0.15
            total_samples = int(sample_rate * duration)
            for index in range(total_samples):
                elapsed = index / sample_rate
                progress = index / total_samples
                envelope = 1.0 - progress
                frequency = 500 + 800 * progress
                value = math.sin(2 * math.pi * frequency * elapsed) * 0.75
                value += random.uniform(-0.2, 0.2)
                sample = int(max(-1.0, min(1.0, value * envelope)) * 28000)
                frames.extend(struct.pack("<h", sample))

        elif kind == "hit":
            # 丸太に刺さる低い音。最初だけノイズを足して、当たった感じを出します。
            duration = 0.18
            total_samples = int(sample_rate * duration)
            for index in range(total_samples):
                elapsed = index / sample_rate
                envelope = math.exp(-index / (sample_rate * 0.04))
                frequency = 160 * math.exp(-index / (sample_rate * 0.05)) + 65
                noise = random.uniform(-0.6, 0.6) if index < sample_rate * 0.02 else 0.0
                value = math.sin(2 * math.pi * frequency * elapsed) * 0.9 + noise
                sample = int(max(-1.0, min(1.0, value * envelope)) * 30000)
                frames.extend(struct.pack("<h", sample))

        elif kind == "gameover":
            # ゲームオーバーを知らせる、低く下降するブザー音です。
            duration = 0.55
            total_samples = int(sample_rate * duration)
            for index in range(total_samples):
                elapsed = index / sample_rate
                progress = index / total_samples
                envelope = 1.0 - progress * 0.7
                frequency = 190 if index < total_samples * 0.45 else 130
                value = math.sin(2 * math.pi * frequency * elapsed)
                value += 0.5 * math.sin(4 * math.pi * frequency * elapsed)
                sample = int(max(-1.0, min(1.0, value * 0.6 * envelope)) * 28000)
                frames.extend(struct.pack("<h", sample))

        wav_file.writeframes(bytes(frames))

    return path


class SoundPlayer:
    """効果音の再生を担当する。Windows以外ではシステムベルに切り替える。"""

    def __init__(self, root):
        self.root = root
        self.paths = {}

        # WAVファイルを使う再生機能はWindowsに限られるため、
        # 他のOSではファイルを作らず bell() に切り替えます。
        if winsound is not None:
            try:
                self.paths = {
                    "throw": create_wav_file("throw"),
                    "hit": create_wav_file("hit"),
                    "gameover": create_wav_file("gameover"),
                }
            except (OSError, wave.Error):
                # 音声ファイルの作成に失敗しても、ゲーム本体は遊べるようにします。
                self.paths = {}

    def play(self, kind):
        """指定した効果音を非同期で鳴らす。再生できない場合はシステムベルを使う。"""
        path = self.paths.get(kind)
        if winsound is not None and path and os.path.exists(path):
            try:
                winsound.PlaySound(
                    path,
                    winsound.SND_FILENAME
                    | winsound.SND_ASYNC
                    | winsound.SND_NODEFAULT,
                )
                return
            except (OSError, RuntimeError):
                # 再生デバイスなどの都合で失敗した場合も、ゲームは続行します。
                pass

        try:
            self.root.bell()
        except tk.TclError:
            # ウィンドウ終了時に呼ばれた場合は何もしません。
            pass


class KnifeOrbitGame:
    """ゲームの状態管理と、Tkinter画面の描画をまとめたクラス。"""

    def __init__(self, root):
        """ウィンドウ、入力操作、最初のレベルを準備する。"""
        self.root = root
        self._fonts = {}
        self.font_family = pick_font_family(root)
        self.root.title(t("window_title"))
        self.root.resizable(False, False)
        self.sound = SoundPlayer(root)

        # スコア記録はこのウィンドウを開いている間だけ保持します。
        self.score = 0
        self.score_records = []
        self.best_score = 0

        # Canvas（描画用の領域）に丸太、ナイフ、文字を描きます。
        self.canvas = tk.Canvas(
            root,
            width=WIDTH,
            height=HEIGHT,
            bg="#171b22",
            highlightthickness=0,
        )
        self.canvas.pack()
        self.canvas.configure(takefocus=True)

        # マウスクリックかスペースキーで投げ、Rキーで最初からやり直します。
        self.canvas.bind("<Button-1>", self.throw_knife)
        self.root.bind("<space>", self.throw_knife)
        self.root.bind("<r>", self.restart)
        self.root.bind("<R>", self.restart)

        # ゲームを開始し、以降は一定間隔で update を呼び出します。
        self.level = 1
        self.start_level()
        self.last_update = time.perf_counter()
        self.root.after(100, self.canvas.focus_set)
        self.update()

    # --- ゲームの状態更新 ---

    def start_level(self):
        """現在のレベルに必要な本数・回転速度などを初期化する。"""
        # READMEのルールに合わせ、レベル n では n + 9 本を用意します。
        self.knives_left = self.level *2 + 3
        self.rotation = 0.0

        # レベルが上がるごとに回転を速くします。偶数レベルは逆向きです。
        self.rotation_direction = 1 if self.level % 2 == 1 else -1
        self.rotation_speed = min(1.7 + (self.level - 1) * 0.16, 5.6)

        # 最初から丸太に1本刺しておき、避ける対象を作ります。
        # angle は丸太に対する相対角度で、回転中も丸太と一緒に動きます。
        self.knives = [{"angle": 0.0}]
        self.projectile_y = START_TIP_Y
        self.state = "playing"

    def throw_knife(self, event=None):
        """投げられる状態なら、ナイフを飛ばし始める。"""
        # 投げている最中やゲーム終了後の連続入力は受け付けません。
        if self.state != "playing" or self.knives_left <= 0:
            return
        self.state = "throwing"
        self.projectile_y = START_TIP_Y
        self.sound.play("throw")

    def restart(self, event=None):
        """ゲームオーバー時などに、レベル1から再開する。"""
        self.level = 1
        self.score = 0
        self.start_level()

    def update(self):
        """時間経過に応じてゲームを進め、画面を再描画する。"""
        # 実際に経過した秒数を使うため、描画間隔の揺れがあっても動きが安定します。
        now = time.perf_counter()
        elapsed = min(now - self.last_update, 0.05)
        self.last_update = now

        # プレイ中は丸太を回転させます。% で角度を 0〜2π に保ちます。
        if self.state in ("playing", "throwing"):
            self.rotation = (
                self.rotation
                + self.rotation_direction * self.rotation_speed * elapsed
            ) % (2 * math.pi)

        # 飛んでいるナイフの先端が丸太に届いたら、衝突判定を行います。
        if self.state == "throwing":
            self.projectile_y -= THROW_SPEED * elapsed
            target_y = CENTER_Y + LOG_RADIUS - 4
            if self.projectile_y <= target_y:
                self.projectile_y = target_y
                self.finish_throw()

        self.draw()
        self.root.after(16, self.update)

    def finish_throw(self):
        """着弾したナイフの衝突を調べ、成功・失敗・レベルクリアを決める。"""
        self.knives_left -= 1
        collided = False

        for knife in self.knives:
            # 丸太に対する角度に丸太の回転角を足すと、画面上の角度になります。
            knife_world_angle = knife["angle"] + self.rotation

            # 角度の差を -π〜π に折り返します。
            # こうすると、0度と360度の境目でも正しい距離で判定できます。
            difference = (knife_world_angle - TARGET_ANGLE + math.pi) % (
                2 * math.pi
            ) - math.pi

            # 角度が近すぎる場合は、既存のナイフに当たったとみなします。
            if abs(difference) < 0.11:
                collided = True
                break

        if collided:
            self.state = "gameover"
            self.record_score()
            self.sound.play("gameover")
            return

        self.sound.play("hit")
        # 投げ先の画面角度から現在の丸太の回転角を引き、
        # 丸太に対する角度として保存します。これで一緒に回転します。
        self.knives.append({"angle": TARGET_ANGLE - self.rotation})
        self.score += 1
        if self.knives_left == 0:
            self.state = "levelup"
            self.root.after(1100, self.next_level)
        else:
            self.state = "playing"

    def record_score(self):
        """今回の最終スコアを記録し、起動中の最高記録を更新する。"""
        self.score_records.append(self.score)
        self.best_score = max(self.score_records)

    def next_level(self):
        """レベルクリア表示の後、次のレベルを開始する。"""
        # タイマー実行前にRキーで再開していた場合は、レベルを進めません。
        if self.state == "levelup":
            self.level += 1
            self.start_level()

    # --- 画面描画 ---

    def font(self, size, bold=False):
        """選択した日本語フォントでサイズと太さを指定する。"""
        key = (size, bold)
        if key not in self._fonts:
            self._fonts[key] = create_ui_font(
                self.root, self.font_family, size, bold
            )
        return self._fonts[key]

    def draw(self):
        """画面を消してから、背景上に各パーツを順番に描く。"""
        self.canvas.delete("all")
        self.draw_header()
        self.draw_arena()
        self.draw_footer()

        if self.state in ("gameover", "levelup"):
            self.draw_overlay()

    def draw_header(self):
        """タイトル、レベル、丸太の回転速度を画面上部に表示する。"""
        self.canvas.create_text(
            46,
            37,
            text=t("header_sub"),
            anchor="w",
            fill="#8e9aaa",
            font=self.font(10, bold=True),
        )
        self.canvas.create_text(
            44,
            72,
            text=t("header_title"),
            anchor="w",
            fill="#f2f4f7",
            font=self.font(24, bold=True),
        )

        self.canvas.create_text(
            666,
            43,
            text=t("score", score=self.score),
            anchor="w",
            fill="#f2bd68",
            font=self.font(13, bold=True),
        )
        self.canvas.create_text(
            666,
            70,
            text=t("best_level", score=self.best_score, level=self.level),
            anchor="w",
            fill="#aeb8c5",
            font=self.font(10),
        )
        self.canvas.create_text(
            666,
            91,
            text=t("spin_speed", speed=self.rotation_speed),
            anchor="w",
            fill="#aeb8c5",
            font=self.font(10),
        )
        self.canvas.create_line(44, 105, WIDTH - 44, 105, fill="#303843", width=1)

    def draw_arena(self):
        """プレイ領域、丸太に刺さったナイフ、投げるナイフを描く。"""
        orbit_radius = 130

        # 点線の円はナイフが回る範囲を示します。
        self.canvas.create_oval(
            CENTER_X - orbit_radius,
            CENTER_Y - orbit_radius,
            CENTER_X + orbit_radius,
            CENTER_Y + orbit_radius,
            outline="#39424f",
            width=1,
            dash=(3, 8),
        )

        self.draw_log()

        # 保存した相対角度に丸太の回転角を足して、各ナイフの位置を求めます。
        for knife in self.knives:
            angle = knife["angle"] + self.rotation
            tip_x = CENTER_X + math.cos(angle) * (LOG_RADIUS - 3)
            tip_y = CENTER_Y + math.sin(angle) * (LOG_RADIUS - 3)
            self.draw_knife(tip_x, tip_y, angle + math.pi, small=True)

        # 飛行中なら現在位置、待機中ならスタート位置にナイフを表示します。
        if self.state in ("playing", "throwing", "gameover"):
            if self.state in ("throwing", "gameover"):
                tip_y = self.projectile_y
            else:
                tip_y = START_TIP_Y
            self.draw_knife(CENTER_X, tip_y, -math.pi / 2)

    def draw_log(self):
        """丸太本体、影、木目を描く。木目も回転させて動きを見せます。"""
        x1 = CENTER_X - LOG_RADIUS
        y1 = CENTER_Y - LOG_RADIUS
        x2 = CENTER_X + LOG_RADIUS
        y2 = CENTER_Y + LOG_RADIUS

        self.canvas.create_oval(
            x1 + 5,
            y1 + 8,
            x2 + 5,
            y2 + 8,
            fill="#0e1116",
            outline="",
        )
        self.canvas.create_oval(
            x1,
            y1,
            x2,
            y2,
            fill="#9b6034",
            outline="#e0a765",
            width=3,
        )
        self.canvas.create_oval(
            x1 + 9,
            y1 + 9,
            x2 - 9,
            y2 - 9,
            fill="#b87940",
            outline="#754626",
            width=2,
        )

        # 放射状の木目を回転角に合わせて描き直し、丸太の回転を分かりやすくします。
        for index in range(8):
            angle = self.rotation + index * (2 * math.pi / 8)
            inner = 27
            outer = 64
            self.canvas.create_line(
                CENTER_X + math.cos(angle) * inner,
                CENTER_Y + math.sin(angle) * inner,
                CENTER_X + math.cos(angle) * outer,
                CENTER_Y + math.sin(angle) * outer,
                fill="#87532f",
                width=3,
                capstyle=tk.ROUND,
            )

        # 小さな節も木目と一緒に動かします。
        for index in range(3):
            angle = self.rotation + index * (2 * math.pi / 3) + 0.35
            knot_x = CENTER_X + math.cos(angle) * 43
            knot_y = CENTER_Y + math.sin(angle) * 43
            self.canvas.create_oval(
                knot_x - 5,
                knot_y - 5,
                knot_x + 5,
                knot_y + 5,
                outline="#754626",
                width=2,
            )

        self.canvas.create_oval(
            CENTER_X - 9,
            CENTER_Y - 9,
            CENTER_X + 9,
            CENTER_Y + 9,
            fill="#754626",
            outline="#e0a765",
            width=2,
        )

    def draw_knife(self, tip_x, tip_y, direction, small=False):
        """先端座標と向きを使い、刃・柄からなるナイフを描く。"""
        # small=True は丸太に刺さったナイフ用の縮小表示です。
        blade_length = 23 if small else 26
        handle_length = 26 if small else 30
        blade_half_width = 4 if small else 5
        handle_half_width = 3 if small else 4

        unit_x = math.cos(direction)
        unit_y = math.sin(direction)
        side_x = -unit_y
        side_y = unit_x

        # 刃の付け根と柄の端を、ナイフの向きと長さから計算します。
        blade_base_x = tip_x - unit_x * blade_length
        blade_base_y = tip_y - unit_y * blade_length
        handle_end_x = blade_base_x - unit_x * handle_length
        handle_end_y = blade_base_y - unit_y * handle_length

        self.canvas.create_polygon(
            tip_x,
            tip_y,
            blade_base_x + side_x * blade_half_width,
            blade_base_y + side_y * blade_half_width,
            blade_base_x - side_x * blade_half_width,
            blade_base_y - side_y * blade_half_width,
            fill="#dce5ec",
            outline="#f7f9fb",
            width=1,
        )
        self.canvas.create_line(
            tip_x,
            tip_y,
            blade_base_x,
            blade_base_y,
            fill="#8393a2",
            width=1,
        )
        self.canvas.create_polygon(
            blade_base_x + side_x * handle_half_width,
            blade_base_y + side_y * handle_half_width,
            blade_base_x - side_x * handle_half_width,
            blade_base_y - side_y * handle_half_width,
            handle_end_x - side_x * handle_half_width,
            handle_end_y - side_y * handle_half_width,
            handle_end_x + side_x * handle_half_width,
            handle_end_y + side_y * handle_half_width,
            fill="#53362a",
            outline="#8b6144",
            width=1,
        )
        self.canvas.create_line(
            blade_base_x + side_x * 7,
            blade_base_y + side_y * 7,
            blade_base_x - side_x * 7,
            blade_base_y - side_y * 7,
            fill="#f2bd68",
            width=2,
        )

    def draw_footer(self):
        """残り本数とキー操作を画面下部に表示する。"""
        self.canvas.create_line(44, 630, WIDTH - 44, 630, fill="#303843", width=1)
        self.canvas.create_text(
            48,
            657,
            text=t("knives", count=self.knives_left),
            anchor="w",
            fill="#f2f4f7",
            font=self.font(15, bold=True),
        )
        self.canvas.create_text(
            WIDTH - 48,
            657,
            text=t("controls"),
            anchor="e",
            fill="#aeb8c5",
            font=self.font(10, bold=True),
        )

    def draw_overlay(self):
        """ゲームオーバーまたはレベルクリア時の案内を重ねて表示する。"""
        self.canvas.create_rectangle(
            0,
            0,
            WIDTH,
            HEIGHT,
            fill="#101319",
            stipple="gray50",
            outline="",
        )
        self.canvas.create_rectangle(
            250,
            240,
            650,
            460,
            fill="#202630",
            outline="#586372",
            width=2,
        )

        if self.state == "gameover":
            title = t("gameover_title")
            message = t("gameover_message")
            color = "#ff8c78"
        else:
            title = t("levelup_title")
            message = t("levelup_message", next_level=self.level + 1)
            color = "#f2bd68"

        self.canvas.create_text(
            CENTER_X,
            285 if self.state == "gameover" else 315,
            text=title,
            fill=color,
            font=self.font(26, bold=True),
        )
        if self.state == "gameover":
            self.canvas.create_text(
                CENTER_X,
                340,
                text=t("final_score", score=self.score),
                fill="#d5dbe3",
                font=self.font(15, bold=True),
            )
            self.canvas.create_text(
                CENTER_X,
                375,
                text=t("session_best", score=self.best_score),
                fill="#f2bd68",
                font=self.font(15, bold=True),
            )
        self.canvas.create_text(
            CENTER_X,
            420 if self.state == "gameover" else 365,
            text=message,
            fill="#d5dbe3",
            font=self.font(12),
        )


def main():
    """Tkinterウィンドウを作成してゲームを起動する。"""
    register_bundled_font()
    root = tk.Tk()
    KnifeOrbitGame(root)
    root.mainloop()


# --- フォント設定 ---
# 日本語フォントがない環境でも確実に字形を表示できるよう、同梱フォントを
# 起動時にプロセス内だけで登録し、登録できた日本語フォントを優先して使います。
BUNDLED_FONT_NAME = "Noto Sans JP"
BUNDLED_FONT_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "assets",
    "fonts",
    "NotoSansJP[wght].ttf",
)
SYSTEM_JAPANESE_FONTS = (
    "Noto Sans CJK JP",
    "Noto Sans JP",
    "IPAexGothic",
    "IPAGothic",
    "Yu Gothic UI",
    "Yu Gothic",
    "Meiryo UI",
    "Meiryo",
    "Hiragino Sans",
)
_FONTCONFIG_LIBRARY = None


def register_bundled_font():
    """同梱フォントを現在のプロセスだけで利用できるよう登録する。"""
    if not os.path.isfile(BUNDLED_FONT_PATH):
        return False

    try:
        if sys.platform == "win32":
            add_font = ctypes.windll.gdi32.AddFontResourceExW
            add_font.argtypes = (ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p)
            add_font.restype = ctypes.c_int
            return bool(add_font(BUNDLED_FONT_PATH, 0x10, None))  # FR_PRIVATE

        if sys.platform == "darwin":
            core_foundation = ctypes.CDLL(
                ctypes.util.find_library("CoreFoundation")
            )
            core_text = ctypes.CDLL(ctypes.util.find_library("CoreText"))
            create_url = core_foundation.CFURLCreateFromFileSystemRepresentation
            create_url.argtypes = (
                ctypes.c_void_p,
                ctypes.c_char_p,
                ctypes.c_long,
                ctypes.c_ubyte,
            )
            create_url.restype = ctypes.c_void_p
            register_url = core_text.CTFontManagerRegisterFontsForURL
            register_url.argtypes = (
                ctypes.c_void_p,
                ctypes.c_uint,
                ctypes.c_void_p,
            )
            register_url.restype = ctypes.c_ubyte
            release = core_foundation.CFRelease
            release.argtypes = (ctypes.c_void_p,)

            path_bytes = os.fsencode(BUNDLED_FONT_PATH)
            font_url = create_url(None, path_bytes, len(path_bytes), False)
            if not font_url:
                return False
            try:
                return bool(register_url(font_url, 1, None))  # process scope
            finally:
                release(font_url)

        if sys.platform.startswith("linux"):
            global _FONTCONFIG_LIBRARY
            library_name = ctypes.util.find_library("fontconfig")
            if not library_name:
                return False
            _FONTCONFIG_LIBRARY = ctypes.CDLL(library_name)
            get_config = _FONTCONFIG_LIBRARY.FcConfigGetCurrent
            get_config.restype = ctypes.c_void_p
            add_font = _FONTCONFIG_LIBRARY.FcConfigAppFontAddFile
            add_font.argtypes = (ctypes.c_void_p, ctypes.c_char_p)
            add_font.restype = ctypes.c_int
            build_fonts = _FONTCONFIG_LIBRARY.FcConfigBuildFonts
            build_fonts.argtypes = (ctypes.c_void_p,)
            build_fonts.restype = ctypes.c_int

            config = get_config()
            if not config or not add_font(config, os.fsencode(BUNDLED_FONT_PATH)):
                return False
            return bool(build_fonts(config))
    except (AttributeError, OSError, TypeError, ValueError):
        return False

    return False


def pick_font_family(root):
    """利用可能な日本語フォントを選び、なければTk標準フォントを使う。"""
    available = {name.casefold(): name for name in tkfont.families(root=root)}
    for family in (BUNDLED_FONT_NAME,) + SYSTEM_JAPANESE_FONTS:
        if family.casefold() in available:
            return available[family.casefold()]
    return tkfont.nametofont("TkDefaultFont", root=root).actual("family")


def create_ui_font(root, family, size, bold=False):
    """指定したフォントで、画面表示用のサイズと太さを設定する。"""
    return tkfont.Font(
        root=root,
        family=family,
        size=size,
        weight="bold" if bold else "normal",
    )


# このファイルを直接実行したときだけゲームを起動します。
if __name__ == "__main__":
    main()
