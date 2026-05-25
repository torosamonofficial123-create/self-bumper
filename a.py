import os
import sys

# なぜ: Render のログ出力がバッファリングによってせき止められる現象を100%回避するため、
# プロセス起動の最優先タイミングで標準出力・標準エラー出力を完全にアンバッファ（即時出力）状態にします。
sys.stdout.reconfigure(line_buffering=True, write_through=True)
sys.stderr.reconfigure(line_buffering=True, write_through=True)

print("🧪 [初期化初期] Python スクリプトの実行を開始しました。", flush=True)

import asyncio
import random
import traceback
from dotenv import load_dotenv
import discord
import discord.state
from aiohttp import web

# ==========================================
# 0. モンキーパッチ（全方向型・超強力安全化アプローチ）
# ==========================================
# なぜ: parse_ready_supplemental 以外にも、ライブラリ内部のパース系メソッドで
# NoneType イテレータクラッシュが無言で発生し、on_ready に進めなくなっている可能性があります。
# 呼び出される可能性のある主要なパース関数をすべて安全な空関数、またはエラー検知用にラップします。

def safe_parse_ready_supplemental(self, data):
    print("🛠️ [パッチログ] parse_ready_supplemental を検知。安全化処理を適用しました。", flush=True)
    self.pending_payments = {}
    if not hasattr(self, '_presences'):
        self._presences = {}
    return None

def make_safe_parser(original_func, name):
    """ 元のパース関数が NoneType やイテレータ起因でクラッシュするのを防ぐラッパー """
    def wrapper(self, data):
        try:
            return original_func(self, data)
        except TypeError as te:
            print(f"⚠️ [パッチ警告] {name} 内で TypeError を検知・抑制しました: {te}", flush=True)
            return None
        except Exception as e:
            print(f"⚠️ [パッチ警告] {name} 内で予期せぬエラーを検知・抑制しました: {e}", flush=True)
            return None
    return wrapper

# 該当するすべてのゲートウェイパース処理に安全防御を施す
discord.state.ConnectionState.parse_ready_supplemental = safe_parse_ready_supplemental

if hasattr(discord.state.ConnectionState, 'parse_ready'):
    discord.state.ConnectionState.parse_ready = make_safe_parser(
        discord.state.ConnectionState.parse_ready, "parse_ready"
    )

print("✅ [初期化完了] すべての接続クラッシュ防止パッチの適用に成功しました。", flush=True)


# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
PORT_STR = os.getenv("PORT", "10000")

print(f"📋 [環境変数確認] TARGET_CHANNEL_ID: {CHANNEL_ID_STR}, PORT: {PORT_STR}", flush=True)

if not TOKEN:
    print("❌ エラー: Renderの環境変数に 'DISCORD_TOKEN' が設定されていません。", file=sys.stderr, flush=True)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
except ValueError as e:
    print(f"❌ 入力バリデーションエラー: 設定値の指定が不正です。{e}", file=sys.stderr, flush=True)
    sys.exit(1)


# ==========================================
# 2. 複数コマンドの設定（データモデル）
# ==========================================
COMMANDS_QUEUE = [
    {"bot_id": 761562078095867916, "name": "up", "interval": 7200},
    {"bot_id": 903541413298450462, "name": "up", "interval": 3600},
    {"bot_id": 981314695543783484, "name": "up", "interval": 3600},
    {"bot_id": 302050872383242240, "name": "bump", "interval": 7200}
]


# ==========================================
# 3. ボットクライアントの初期化とタスク管理
# ==========================================
bot = discord.Client()

async def run_single_command_loop(channel, cmd_info):
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🔎 [検索開始] Bot ID: {bot_id} の '/{cmd_name}' コマンドを探索中...", flush=True)
        await asyncio.sleep(1.5)
        
        commands_list = await channel.application_commands(bot_id)
        
        if not commands_list:
            print(f"❌ [探索失敗] Bot ID: {bot_id} からコマンドを1つも取得できませんでした。", file=sys.stderr, flush=True)
            return

        found_names = [getattr(c, 'name', 'unknown') for c in commands_list]
        print(f"📋 [情報] Bot ID: {bot_id} で発見した全コマンド: {found_names}", flush=True)

        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"❌ [探索失敗] Bot ID: {bot_id} に '/{cmd_name}' は存在しません。", file=sys.stderr, flush=True)
            return

        print(f"🎯 [探索成功] コマンド捕捉完了: Bot ID: {bot_id} -> '/{cmd_name}'", flush=True)

        # --- 初回送信 ---
        print(f"⚡ [送信直前] チャンネル(ID: {channel.id}) へ '/{cmd_name}' を送信します...", flush=True)
        res = await target_command.send(channel=channel)
        print(f"✨ [送信完了確認] '/{cmd_name}' の送信メソッドが通過。応答: {res}", flush=True)
        
        # --- 定期ループ ---
        while True:
            yuragi = random.uniform(5.0, 15.0)
            total_delay = base_delay + yuragi
            
            print(f"⏳ [待機] 次の送信まで {total_delay:.2f} 秒待機します (Bot: {bot_id})", flush=True)
            await asyncio.sleep(total_delay)
            
            print(f"⚡ [定期送信直前] '/{cmd_name}' を送信します...", flush=True)
            res = await target_command.send(channel=channel)
            print(f"🔥 [定期送信完了確認] '/{cmd_name}' のループ送信が通過。応答: {res}", flush=True)
        
    except discord.Forbidden as e:
        print(f"🛑 [エラー: Forbidden] 権限がありません。詳細: {e}", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"💥 [エラー: HTTPException] ステータス: {getattr(http_err, 'status', '不明')}, メッセージ: {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"🚨 [エラー: 予期せぬ例外] ループ内でエラーが発生しました: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)


@bot.event
async def on_ready():
    """ ログイン完了イベント """
    print(f"✅ [ログイン成功] ログイン完了を確認しました！ ユーザー: {bot.user}", flush=True)
    
    print("⏳ 内部セッション同期のため、5秒間待機します...", flush=True)
    await asyncio.sleep(5.0)
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"🔍 [キャッシュミス] チャンネルID {TARGET_CHANNEL_ID} をAPIから直接取得します...", flush=True)
        try:
            channel = await bot.fetch_channel(TARGET_CHANNEL_ID)
        except Exception as e:
            print(f"🛑 [致命的エラー] チャンネル情報の取得に失敗しました: {e}", file=sys.stderr, flush=True)
            return

    print(f"📂 [ターゲット特定] 配信先チャンネル名: #{getattr(channel, 'name', '不明')} (ID: {channel.id})", flush=True)
    print("🔄 各コマンドのタスク監視ループを順次スケジュールします...", flush=True)
    
    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("📢 すべての並行監視タスクがバックグラウンドに登録されました。", flush=True)


# ==========================================
# 4. Webサーバーの設定とメインルーチン
# ==========================================
async def handle_health_check(request):
    return web.Response(text="Bot is running smoothly", status=200)

async def main():
    app = web.Application()
    app.router.add_get("/", handle_health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    
    print(f"🌐 接続待ち受けを開始します (Port: {PORT})", flush=True)
    await site.start()
    print("📢 Webサーバーが正常にポートを開放しました。ヘルスチェック準備完了。", flush=True)

    try:
        # なぜ: bot.start が開始されることすらログに出ない状態を追うため、直前に明示的な出力を行います。
        print("🔌 Discord ゲートウェイへの接続処理 (bot.start) を開始します...", flush=True)
        await asyncio.gather(
            bot.start(TOKEN),
            asyncio.Event().wait()
        )
    except discord.LoginFailure:
        print("❌ エラー: Discordトークンが無効です。環境変数を確認してください。", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"🚨 メインループ内で致命的なエラーが発生しました: {e}", flush=True)
        traceback.print_exc(file=sys.stderr)
    finally:
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
