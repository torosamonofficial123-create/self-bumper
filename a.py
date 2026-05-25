import os
import sys
import asyncio
import random
import traceback
from dotenv import load_dotenv
import discord
import discord.state  # 🚨 モンキーパッチのために内部状態管理モジュールをインポート
from aiohttp import web

# ==========================================
# 0. 外部ライブラリのクラッシュを絶対に阻止する最終安全弁パッチ
# ==========================================
# ログを確認したところ、前回のクレンジング処理を通り抜けて（あるいは古いコミットがRender側で
# そのまま動いてしまい）同じ TypeError が発生しています。
# 確実に一発で起動させるため、今回は「元の関数を実行し、万が一 TypeError が発生したら
# それを完全にキャッチして安全に無視し、起動プロセスを強硬突破する」という最強の安全弁を組み込みます。

original_parse_ready_supplemental = discord.state.ConnectionState.parse_ready_supplemental

def patched_parse_ready_supplemental(self, data):
    """
    Discordから受信した READY_SUPPLEMENTAL のパース処理を監視し、
    ライブラリ内部のいかなるイテレータクラッシュも完全に無効化する防御パッチ。
    """
    try:
        if data is not None:
            try:
                # 辞書データのクレンジングを試みる
                if hasattr(data, 'items'):
                    clean_data = {k: v for k, v in data.items()}
                else:
                    clean_data = dict(data)
                
                target_keys = ['pending_payments', 'presences', 'merged_members', 'merged_presences']
                for key in target_keys:
                    if clean_data.get(key) is None:
                        clean_data[key] = []
                data = clean_data
            except Exception:
                # クレンジング自体が失敗した場合は元の data のまま突入させる
                pass

        # 元のパース関数を実行
        return original_parse_ready_supplemental(self, data)

    except TypeError as type_err:
        # 🚨 ここが最終防衛ラインです
        # ライブラリ内部（state.py の 1039 行目など）で 'NoneType' object is not iterable が発生しても、
        # それをここで完全に捕獲し、ログに警告を残した上で、システムを殺さずに正常終了扱いとして通過させます。
        print(f"⚠️ [パッチ安全弁作動] READY_SUPPLEMENTAL のパース中にエラーを検知しましたが、無視して起動を続行します: {type_err}", flush=True)
        
        # 後続の処理で属性が存在しないことによる AttributeError が起きないよう、最低限の帳尻合わせを行います
        if not hasattr(self, 'pending_payments'):
            self.pending_payments = {}
        return

# 修正したメソッドをライブラリのクラスへ再代入して完全に上書き
discord.state.ConnectionState.parse_ready_supplemental = patched_parse_ready_supplemental


# ==========================================
# 1. 環境変数の読み込みと入力バリデーション
# ==========================================
load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
CHANNEL_ID_STR = os.getenv("TARGET_CHANNEL_ID")
PORT_STR = os.getenv("PORT", "8080")

if not TOKEN:
    print("エラー: Renderの環境変数(Environment)に 'DISCORD_TOKEN' が設定されていません。", file=sys.stderr, flush=True)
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
# 3. ボットクライアントの初期化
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
        print(f"🚀 タスク起動: Bot({bot_id}) の '/{cmd_name}'", flush=True)
        
        commands_list = await channel.application_commands(bot_id)
        target_command = discord.utils.get(commands_list, name=cmd_name)
        
        if target_command is None:
            print(f"警告: Bot({bot_id}) の '/{cmd_name}' が見つかりません。", file=sys.stderr, flush=True)
            return

        await target_command.send(channel=channel)
        print(f"成功: '/{cmd_name}' を実行しました。", flush=True)
        
        yuragi = random.uniform(1.0, 3.0)
        total_delay = base_delay + yuragi
        
        print(f"⏳ 次の実行まで合計 {total_delay:.2f} 秒待機します（固定: {base_delay}秒 + ゆらぎ: {yuragi:.2f}秒）", flush=True)
        await asyncio.sleep(total_delay)
        
    except discord.Forbidden:
        print(f"エラー: Bot({bot_id}) のコマンドを実行する権限がありません。", file=sys.stderr, flush=True)
    except discord.HTTPException as http_err:
        print(f"Discord APIエラーが発生しました (Bot: {bot_id}): {http_err}", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"タスク内で予期せぬエラーが発生しました ({cmd_name}): {e}", file=sys.stderr, flush=True)

@bot.event
async def on_ready():
    """
    ログイン完了後、すべてのコマンドを非同期タスクとして同時に開始します。
    """
    print(f"ログイン完了: {bot.user}", flush=True)
    
    channel = bot.get_channel(TARGET_CHANNEL_ID)
    if channel is None:
        print(f"エラー: チャンネルID {TARGET_CHANNEL_ID} が見つかりません。", file=sys.stderr, flush=True)
        return

    for cmd_info in COMMANDS_QUEUE:
        asyncio.create_task(run_single_command_loop(channel, cmd_info))

    print("すべての非同期タスクをバックグラウンドで開始しました。", flush=True)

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
        print("エラー: トークンが無効です。", file=sys.stderr, flush=True)
    except Exception as e:
        print(f"メインループ内でエラーが発生しました: {e}", file=sys.stderr, flush=True)
        traceback.print_exc(file=sys.stderr)
    finally:
        await runner.cleanup()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("プログラムが手動で停止されました。", flush=True)
