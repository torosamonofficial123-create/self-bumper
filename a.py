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
# 0. モンキーパッチ（メソッドの完全置換アプローチ）
# ==========================================
def completely_replaced_parse_ready_supplemental(self, data):
    """ 元の関数のクラッシュを回避するために安全な空のデータで初期化する置換関数 """
    self.pending_payments = {}
    if not hasattr(self, '_presences'):
        self._presences = {}
    return None

discord.state.ConnectionState.parse_ready_supplemental = completely_replaced_parse_ready_supplemental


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
    """
    特定のBotのコマンドを、安定したセッション上で実行する独立並列タスク。
    """
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🚀 タスク起動: Bot({bot_id}) の '/{cmd_name}' コマンド取得を試みます...", flush=True)
        
        # なぜ: セキュリティ・セッションの安定化のため、取得処理の直前に僅かなディレイを入れます。
        await asyncio.sleep(1.0)
        
        # チャンネルオブジェクトから対象Botのアプリケーションコマンドをフェッチ
        commands_list = await channel.application_commands(bot_id)
        
        if not commands_list:
            print(f"⚠️ 警告: Bot({bot_id}) のコマンドリストが空です。Botがサーバーにいないか、コマンドがありません。", file=sys.stderr, flush=True)
            return

        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"❌ 警告: Bot({bot_id}) の中に '/{cmd_name}' という名前のコマンドが見つかりません。", file=sys.stderr, flush=True)
            return

        print(f"🎯 コマンド確認成功: Bot({bot_id}) の '/{cmd_name}' を補足しました。配信を開始します。", flush=True)

        # 初回実行
        await target_command.send(channel=channel)
        print(f"✨ 成功: '/{cmd_name}' (Bot: {bot_id}) の初回実行に成功しました。", flush=True)
        
        # 定期実行ループ
        while True:
            yuragi = random.uniform(5.0, 15.0)  # なぜ: 短すぎるゆらぎは検知リスクがあるため、少し幅を持たせます
            total_delay = base_delay + yuragi
            
            print(f"⏳ 次の実行まで {total_delay:.2f} 秒待機します (Bot: {bot_id}, /{cmd_name})", flush=True)
            await asyncio.sleep(total_delay)
            
            await target_command.send(channel=channel)
            print(f"🔥 成功: '/{cmd_name}' (Bot: {bot_id}) を定期ループ実行しました。", flush=True)
        
    except discord.Forbidden:
        print(f"🛑 権限エラー: Bot({bot_id}) のコマンドを実行する権限がこのチャンネルにありません。", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"💥 Discord APIエラー (Bot: {bot_id}): {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"🚨 タスク内例外発生 ({cmd_name} / Bot: {bot_id}): {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)


@bot.event
async def on_ready():
    """
    ログイン完了イベント。
    """
    print(f"✅ ログイン完了確認: {bot.user} として正常に接続されました！", flush=True)
    
    # なぜ: ログイン直後はゲートウェイの内部セッションやキャッシュが完全に同期しきっていないため、
    # 接続直後のリクエスト送信は高確率で消失、あるいはサーバー側で弾かれます。5秒完全に待機します。
    print("⏳ セッションの完全な同期を待つため、5秒間待機します...", flush=True)
    await asyncio.sleep(5.0)
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"❌ エラー: チャンネルID {TARGET_CHANNEL_ID} をキャッシュから取得できませんでした。手動でフェッチを試みます...", file=sys.stderr, flush=True)
        try:
            channel = await bot.fetch_channel(TARGET_CHANNEL_ID)
        except Exception as e:
            print(f"🛑 致命的エラー: チャンネルのフェッチに完全に失敗しました。IDが正しいか、Botが該当サーバーにいるか確認してください: {e}", file=sys.stderr, flush=True)
            return

    print(f"📂 対象チャンネルを確認: #{channel.name} (ID: {channel.id})", flush=True)
    print("🔄 自動送信タスクのスケジュールを開始します...", flush=True)
    
    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("📢 すべてのコマンド監視ループがバックグラウンドで起動しました。", flush=True)


# ==========================================
# 4. Webサーバーの設定とメインルーチン
# ==========================================
async def handle_health_check(request):
    """ Renderの生存監視(Health Check)に応答するためのエンドポイント """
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
        await asyncio.gather(
            bot.start(TOKEN),
            asyncio.Event().wait()
        )
    except discord.LoginFailure:
        print("エラー: Discordトークンが無効です。環境変数を確認してください。", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"メインループ内で致命的なエラーが発生しました: {e}", flush=True)
        traceback.print_exc(file=sys.stderr)
    finally:
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
