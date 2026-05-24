import os
import sys
import asyncio
import random
from dotenv import load_dotenv
import discord
from discord.ext import commands
from aiohttp import web  # 🌐 RenderのWeb Service用HTTPサーバーのためのインポート

# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
# Renderは動的にポートを割り当てるため、環境変数 PORT を取得（デフォルトは8080）
PORT_STR = os.getenv("PORT", "8080")

if not TOKEN:
    print("エラー: .env ファイルに 'DISCORD_TOKEN' が設定されていません。", file=sys.stderr)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
except ValueError as e:
    print(f"入力バリデーションエラー: 設定値の指定が不正です。{e}", file=sys.stderr)
    sys.exit(1)

# ==========================================
# 2. 複数コマンドの設定（データモデル）
# ==========================================
COMMANDS_QUEUE = [
    {
        "bot_id": 761562078095867916,
        "name": "up",
        "interval": 7200
    },
    {
        "bot_id": 903541413298450462,
        "name": "up",
        "interval": 3600
    },
    {
        "bot_id": 981314695543783484,
        "name": "up",
        "interval": 3600
    },
    {
        "bot_id": 302050872383242240,
        "name": "bump",
        "interval": 7200
    }
]

# ==========================================
# 3. ボットクライアントの初期化
# ==========================================
# discord.py-selfにはIntentsクラスが存在せずエラーとなるため、関連行および引数(intents=intents)を完全に消去しました
bot = commands.Bot(command_prefix="!", self_bot=True)

async def run_single_command_loop(channel, cmd_info):
    """
    特定のBotのコマンドを、ランダムなゆらぎを挟みながら独立して実行する並列タスク。
    """
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🚀 タスク起動: Bot({bot_id}) の '/{cmd_name}'")
        
        commands_list = await channel.application_commands(bot_id)
        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"警告: Bot({bot_id}) の '/{cmd_name}' が見つかりません。", file=sys.stderr)
            return

        await target_command.send(channel=channel)
        print(f"成功: '/{cmd_name}' を実行しました。")
        
        yuragi = random.uniform(1.0, 3.0)
        total_delay = base_delay + yuragi
        
        print(f"⏳ 次の実行まで合計 {total_delay:.2f} 秒待機します（固定: {base_delay}秒 + ゆらぎ: {yuragi:.2f}秒）")
        await asyncio.sleep(total_delay)
        
    except discord.Forbidden:
        print(f"エラー: Bot({bot_id}) のコマンドを実行する権限がありません。", file=sys.stderr)
    except discord.HTTPException as http_err:
        print(f"Discord APIエラーが発生しました (Bot: {bot_id}): {http_err}", file=sys.stderr)
    except Exception as e:
        print(f"タスク内で予期せぬエラーが発生しました ({cmd_name}): {e}", file=sys.stderr)

@bot.event
async def on_ready():
    """
    ログイン完了後、すべてのコマンドを非同期タスクとして同時に開始します。
    """
    print(f"ログイン完了: {bot.user}")
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"エラー: チャンネルID {TARGET_CHANNEL_ID} が見つかりません。", file=sys.stderr)
        return

    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("すべての非同期タスクをバックグラウンドで開始しました。")

# ==========================================
# 4. Webサーバーの設定とメインルーチン
# ==========================================
async def handle_health_check(request):
    """
    Renderや外部ツール（UptimeRobot等）からのPingに対して200 OKを返すハンドラー。
    """
    return web.Response(text="Bot is running", status=200)

async def main():
    """
    Webサーバーの起動とDiscord Botの接続を同一イベントループ上で並行管理するメイン関数。
    """
    # aiohttpのアプリケーションとルーティングの設定
    app = web.Application()
    app.router.add_get("/", handle_health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    # Renderから指定されたポート、かつすべてのIP(0.0.0.0)からのリクエストを待ち受ける設定
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    
    try:
        print(f"🌐 接続待ち受けを開始します (Port: {PORT})")
        # WebサーバーとDiscord Botの起動を並行して実行
        await asyncio.gather(
            site.start(),
            bot.start(TOKEN)  # bot.run()の代わりに非同期用のbot.start()を使用
        )
    except discord.LoginFailure:
        print("エラー: トークンが無効です。", file=sys.stderr)
    except Exception as e:
        print(f"メインループ内でエラーが発生しました: {e}", file=sys.stderr)
    finally:
        # 終了時にWebサーバーのサーバーリソースを解放する
        await runner.cleanup()

if __name__ == "__main__":
    try:
        # 非同期メイン関数を実行
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で停止されました。")
