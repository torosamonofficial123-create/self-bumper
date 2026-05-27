import os
import sys

# なぜ: ログの完全即時出力を最優先するため、起動直後に強制アンバッファ設定を行います。
sys.stdout.reconfigure(line_buffering=True, write_through=True)
sys.stderr.reconfigure(line_buffering=True, write_through=True)

print("🧪 [初期化] スクリプトの実行を開始しました。", flush=True)

import asyncio
import random
import traceback
from dotenv import load_dotenv
import discord
import discord.state
from aiohttp import web

# ==========================================
# 0. モンキーパッチ
# ==========================================
def completely_replaced_parse_ready_supplemental(self, data):
    print("🛠️ [パッチログ] parse_ready_supplemental を検知。安全化を適用。", flush=True)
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
    print("❌ エラー: DISCORD_TOKEN が設定されていません。", file=sys.stderr, flush=True)
    sys.exit(1)

try:
    if not CHANNEL_ID_STR:
        raise ValueError("TARGET_CHANNEL_ID が設定されていません。")
    TARGET_CHANNEL_ID = int(CHANNEL_ID_STR)
    PORT = int(PORT_STR)
except ValueError as e:
    print(f"❌ バリデーションエラー: {e}", file=sys.stderr, flush=True)
    sys.exit(1)


# ==========================================
# 2. コマンド設定
# ==========================================
COMMANDS_QUEUE = [
    {"bot_id": 761562078095867916, "name": "up", "interval": 7200},
    {"bot_id": 903541413298450462, "name": "up", "interval": 3600},
    {"bot_id": 981314695543783484, "name": "up", "interval": 3600},
    {"bot_id": 302050872383242240, "name": "bump", "interval": 7200}
]


# ==========================================
# 3. ボットクライアントの初期化と「独立タスク駆動」
# ==========================================
bot = discord.Client()

async def run_single_command_loop(channel, cmd_info):
    bot_id = cmd_info["bot_id"]
    cmd_name = cmd_info["name"]
    base_delay = cmd_info["interval"]

    try:
        print(f"🔎 [タスク内部] Bot ID: {bot_id} の '/{cmd_name}' 検索を開始します...", flush=True)
        
        commands_list = await channel.application_commands(bot_id)
        
        if not commands_list:
            print(f"❌ [タスク内部] Bot ID: {bot_id} からコマンドリストを取得できませんでした。", file=sys.stderr, flush=True)
            return

        found_names = [getattr(c, 'name', 'unknown') for c in commands_list]
        print(f"📋 [タスク内部] Bot ID: {bot_id} の発見コマンド一覧: {found_names}", flush=True)

        target_command = discord.utils.get(commands_list, name=cmd_name)
        if target_command is None:
            print(f"❌ [タスク内部] '/{cmd_name}' が見つかりません。", file=sys.stderr, flush=True)
            return

        print(f"⚡ [即時送信直前] チャンネルへ '/{cmd_name}' を送信します...", flush=True)
        res = await target_command.send(channel=channel)
        print(f"✨ [送信成功ログ] '/{cmd_name}' (Bot: {bot_id}) の実行命令が通過！", flush=True)

        while True:
            yuragi = random.uniform(5.0, 15.0)
            total_delay = base_delay + yuragi
            print(f"⏳ [待機スケジュール] 次の送信まで {total_delay:.2f} 秒待機します (Bot: {bot_id})", flush=True)
            await asyncio.sleep(total_delay)
            
            print(f"⚡ [定期送信直前] '/{cmd_name}' を送信します...", flush=True)
            await target_command.send(channel=channel)
            print(f"🔥 [定期送信成功ログ] '/{cmd_name}' 実行完了。", flush=True)

    except Exception as e:
        print(f"🚨 [エラー] 実行ループ内で例外が発生しました (Bot: {bot_id}): {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)


async def startup_automation_task():
    """
    なぜ: asyncio.gather の中で bot.start と並列に走らせると、bot.start の内部ネットワークループ
    にスレッドリソースが占有され、このコルーチンの asyncio.sleep(10.0) 以降のステップが
    イベントループ上で一生呼び出されなくなる現象（タスクの飢餓）が起きている可能性があります。
    独立した完全な別タスク（Top-level Task）としてループに放り込み、確実に実行を担保します。
    """
    print("⏳ [独立自動タスク] 起動完了。安全マージンとして15秒間待機します。Botの接続を待ちます...", flush=True)
    
    # なぜ: 確実にループのコントロールを渡すため、細かく数回に分けて sleep を実行します。
    for i in range(15):
        await asyncio.sleep(1.0)
        if i % 5 == 0:
            print(f"⏳ [独立自動タスク] 接続待機中... ({i}/15秒)", flush=True)

    print(f"🔍 [独立自動タスク] ターゲットチャンネル ID: {TARGET_CHANNEL_ID} のフェッチを実行します...", flush=True)
    try:
        # なぜ: キャッシュ(bot.get_channel)がパッチの影響で更新されない可能性が高いため、HTTPリクエストで強制フェッチします。
        channel = await bot.fetch_channel(TARGET_CHANNEL_ID)
        print(f"📂 [ターゲット特定] 配信先チャンネルの捕捉に成功: #{getattr(channel, 'name', '不明')} (ID: {channel.id})", flush=True)
    except Exception as e:
        print(f"🛑 [独立自動タスク・エラー] チャンネルのフェッチに失敗しました。Botのセッションが未確立、またはIDが不正です: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
        return

    print("🔄 各コマンドの送信タスクをイベントループに個別に投入します...", flush=True)
    for cmd_info in COMMANDS_QUEUE:
        asyncio.ensure_future(run_single_command_loop(channel, cmd_info))


# ==========================================
# 4. Webサーバーとメインルーチン
# ==========================================
async def handle_health_check(request):
    return web.Response(text="Bot is running smoothly", status=200)

async def main():
    app = web.Application()
    app.router.add_get("/", handle_health_check)
    
    runner = web.AppRunner(app)
    await runner.setup()
    
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    print(f"🌐 接続待ち受けを開始します (Port: {PORT})。ヘルスチェック準備完了。", flush=True)

    # なぜ: asyncio.gather 内での同時待機だと、bot.start(TOKEN) のゲートウェイループが
    # 例外を内部で握り潰して固まった際、一緒に並べた startup_automation_task まで
    # 道連れでフリーズ（スタック）します。
    # 完全に独立した Future として個別にイベントループへ登録（ensure_future）することで、
    # 互いのタスクのブロッキング影響を完全に排除します。
    print("🔌 [タスク登録] Discord 接続タスクを独立して生成します...", flush=True)
    asyncio.ensure_future(bot.start(TOKEN))
    
    print("🔌 [タスク登録] 自動コマンド配備タスクを独立して生成します...", flush=True)
    asyncio.ensure_future(startup_automation_task())
    
    # なぜ: メインループが即座に終了してプロセスが死ぬのを防ぐため、永久待機イベントを配置します。
    print("📢 すべての最上位独立タスクの登録が完了しました。メインループを維持します。", flush=True)
    await asyncio.Event().wait()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で終了されました。", flush=True)
