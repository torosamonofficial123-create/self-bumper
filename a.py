import os
import sys
import asyncio
import random
import traceback
from dotenv import load_dotenv
import discord
import discord.state
from aiohttp import web

# ==========================================
# 0. モンキーパッチ（辞書の直接書き換えアプローチ）
# ==========================================
# なぜ: Proxyクラスを用いた前回のフックでは、ライブラリ内部での評価時に
# すり抜けが発生し、'NoneType' object is not iterable が再発しました。
# これを完璧に防ぐため、複雑なクラスは使わず、引数 data (辞書) の中身を
# 物理的に書き換え、None を 空リスト [] に上書きする最も確実な手法を採用します。

original_parse_ready_supplemental = discord.state.ConnectionState.parse_ready_supplemental

def patched_parse_ready_supplemental(self, data):
    """
    data 辞書内の特定のキーが None の場合、強制的に空リスト [] に書き換えてから
    元の関数へ渡すことで、内部でのリスト内包表記クラッシュを根本的に防ぎます。
    """
    if isinstance(data, dict):
        # 🚨 クラッシュの原因となる（またはなり得る）配列要素のキー一覧
        target_keys = [
            'pending_payments', 
            'presences', 
            'merged_members', 
            'merged_presences',
            'guilds',
            'voice_states'
        ]
        
        for key in target_keys:
            # keyが存在し、かつ値が None である場合のみ、物理的に空リストを代入する
            if key in data and data[key] is None:
                data[key] = []
                
    # 完全に浄化された辞書データを元のパース処理へ渡す
    return original_parse_ready_supplemental(self, data)

# ライブラリのクラスへパッチを適用
discord.state.ConnectionState.parse_ready_supplemental = patched_parse_ready_supplemental


# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
PORT_STR = os.getenv("PORT", "10000")

if not TOKEN:
    print("エラー: Renderの環境変数に 'DISCORD_TOKEN' が設定されていません。", file=sys.stderr, flush=True)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
except ValueError as e:
    print(f"入力バリデーションエラー: 設定値の指定が不正です。{e}", file=sys.stderr, flush=True)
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
# 3. ボットクライアントの初期化とタスク管理
# ==========================================
bot = discord.Client()

async def run_single_command_loop(channel, cmd_info):
    """
    特定のBotのコマンドを、ランダムなゆらぎを挟みながら独立して実行する並列タスク。
    """
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🚀 タスク起動: Bot({bot_id}) の '/{cmd_name}' 監視ループを開始します。", flush=True)
        
        commands_list = await channel.application_commands(bot_id)
        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"警告: Bot({bot_id}) の '/{cmd_name}' が見つかりません。", file=sys.stderr, flush=True)
            return

        # 初回実行
        await target_command.send(channel=channel)
        print(f"成功: '/{cmd_name}' (Bot: {bot_id}) を実行しました。", flush=True)
        
        # 定期実行ループ
        while True:
            yuragi = random.uniform(1.0, 3.0)
            total_delay = base_delay + yuragi
            
            print(f"⏳ 次の実行まで合計 {total_delay:.2f} 秒待機します（固定: {base_delay}秒 + ゆらぎ: {yuragi:.2f}秒）", flush=True)
            await asyncio.sleep(total_delay)
            
            await target_command.send(channel=channel)
            print(f"成功: '/{cmd_name}' (Bot: {bot_id}) をループ実行しました。", flush=True)
        
    except discord.Forbidden:
        print(f"エラー: Bot({bot_id}) のコマンドを実行する権限がありません。チャンネルの権限を確認してください。", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"Discord APIエラーが発生しました (Bot: {bot_id}): {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"タスク内で予期せぬエラーが発生しました ({cmd_name}): {e}", file=sys.stderr, flush=True)


@bot.event
async def on_ready():
    """
    ログイン完了イベント。すべての自動送信コマンドをバックグラウンドで並行稼働させます。
    """
    print(f"✅ ログイン完了確認: {bot.user} として正常に接続されました！", flush=True)
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"エラー: チャンネルID {TARGET_CHANNEL_ID} が見つかりません。Botがサーバーに参加しているか確認してください。", file=sys.stderr, flush=True)
        return

    print("🔄 自動送信タスクのスケジュールを開始します...", flush=True)
    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("📢 すべての非同期タスクがバックグラウンドで正常に稼働を開始しました。", flush=True)


# ==========================================
# 4. Webサーバーの設定とメインルーチン
# ==========================================
async def handle_health_check(request):
    """ Renderの生存監視(Health Check)に応答するためのエンドポイント """
    return web.Response(text="Bot is running smoothly", status=200)

async def main():
    """ WebサーバーとDiscord Botを並行稼働させる主処理 """
    app = web.Application()
    app.router.add_get("/", handle_health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    
    try:
        print(f"🌐 接続待ち受けを開始します (Port: {PORT})", flush=True)
        await site.start()
        await bot.start(TOKEN)
    except discord.LoginFailure:
        print("エラー: Discordトークンが無効です。環境変数を確認してください。", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"メインループ内で致命的なエラーが発生しました: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
    finally:
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
