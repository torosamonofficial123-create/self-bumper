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
# 0. 外部ライブラリのバグを修正するモンキーパッチ（強化版）
# ==========================================
# 前回のクラッシュは、Discordから渡される data が純粋な dict 型を継承していない
# 特殊なマッピングオブジェクトであったため、型チェックをすり抜けて発生していました。
# どんなマッピングオブジェクトであっても安全に変更可能にする例外ハンドリングを追加。

original_parse_ready_supplemental = discord.state.ConnectionState.parse_ready_supplemental

def patched_parse_ready_supplemental(self, data):
    """
    Discordから受信したデータ内の各フィールドを検証し、None であれば空のリストに補正するラッパー関数。
    イミュータブル（変更不能）なマッピングオブジェクトだった場合も自動で辞書に変換してパッチを適用します。
    """
    if data is not None:
        target_keys = ['pending_payments', 'presences', 'merged_members', 'merged_presences']
        for key in target_keys:
            try:
                # 通常の辞書であれば直接 None を空リストに置き換える
                if data.get(key) is None:
                    data[key] = []
            except (TypeError, AttributeError):
                # 変更不可能なオブジェクト、または dict を直接継承していない場合は
                # 辞書型としてシャローコピーを再生成し、値を安全に上書きできるように補正
                try:
                    data = dict(data)
                    if data.get(key) is None:
                        data[key] = []
                except Exception:
                    # 万が一辞書変換すらできない不正なオブジェクトの場合は処理をスキップ
                    pass
            except Exception:
                pass
                
    # 補正を完了、またはスキップしたデータを元の解析メソッドに引き渡す
    return original_parse_ready_supplemental(self, data)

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
