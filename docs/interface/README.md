# interface

サブシステムの外部インターフェースと処理フロー（サブシステム結合テストの元）

## 目次

<!-- table: {"kind": "data"} -->

| ページ | 概要 |
| --- | --- |
| [マーケットプレイスの登録](./IF-489-69.yaml) | Claude Code がマーケットプレイスとして登録するときに読む marketplace.json の構造 |
| [プラグインの読み込み](./IF-489-68.yaml) | Claude Code がインストールして読み込む plugin.json とフォルダの構造 |
| [エージェントフローの参照](./IF-565-1.yaml) | agent-flows/: MindStella のセッションが project-index で引く起動・コメントの取り込み・記録のエージェントフロー |
| [起動スクリプトの登録](./IF-489-67.yaml) | mindstella register: 起動スクリプトを呼ぶ mindstella・mindstella-{名前} と環境変数を、ログインシェルの設定に登録・読み返し・外す |
| [プレビューを開く](./IF-489-71.yaml) | URL のハッシュが指す画面と項目を、サーバーから読んだ記録で開き、書き換えで再描画し、回答・意見を送信する |
| [SPAを開く](./IF-489-70.yaml) | React のプレビューを `/spa/` で開き、記録を読んで search params が指す画面を描き、書き換えの通知で再描画する |
| [起動のコマンド](./IF-489-56.yaml) | bin/mindstella: 依存を確かめ、常駐サーバーが落ちていれば起動して、MindStella の API でワークスペースと MindStella のセッションを作り、そのペインへつなぐ。server のサブコマンドで常駐サーバーを確かめ・止め・再起動し、register のサブコマンドで起動スクリプトを登録する |
| [依存の確認](./IF-489-27.yaml) | check_env.py: スキル専用の仮想環境の Python と PyYAML・jsonschema・mcp・sse-starlette・Jinja2 のバージョンを確かめる |
| [MCP サーバーの起動](./IF-489-1.yaml) | 常駐の MCP サーバー mindstella を HTTP で待ち受ける。全てのツールに共通の結果とエラーの返し方 |
| [常駐サーバーの起動の確認](./IF-489-38.yaml) | ensure_server.py: SessionStart のフックと起動のコマンドが、落ちていた常駐サーバーを systemd --user で起動し、古いコードなら再起動を案内する |
| [セッションの値の注入](./IF-489-15.yaml) | inject_session.py: PreToolUse のフックが、呼んだセッションの作業フォルダとペインをツールの引数に入れる |
| [常駐サーバーの状態](./IF-489-37.yaml) | server_status: 待ち受けのポート・バージョンと、配信しているワークスペースを返す |
| [常駐サーバーの停止](./IF-489-36.yaml) | server_stop: 配信を全て止めて常駐サーバーを終える |
| [ワークスペースの作成](./IF-531-1.yaml) | POST /workspaces: 許可するフォルダの下にワークスペースの記録を作るか開き、配信元に登録して ID と画面の URL を返す |
| [ワークスペースの一覧](./IF-597-2.yaml) | GET /workspaces: クローズしていないワークスペースの ID・題名・画面の URL を、何も書き換えずに返す |
| [状態の取得](./IF-597-1.yaml) | GET /workspaces/{id}: ワークスペースと MindStella のセッションの状態を、何も書き換えずに返す |
| [画面を開ける状態に戻す](./IF-937-1.yaml) | POST /workspaces/{id}/preview: ワークスペースの配信と外の入口の登録を確認し、足りないものをやり直して画面の URL を返す |
| [MindStella のセッションの作成](./IF-531-2.yaml) | POST /workspaces/{id}/sessions: MindStella のセッションを tmux のペインで起動し、準備ができてから ID・ペイン・画面の URL を返す |
| [MindStella のセッションの一覧](./IF-531-3.yaml) | GET /workspaces/{id}/sessions: 最後の MindStella のセッションの状態を返す |
| [MindStella のセッションの停止](./IF-531-4.yaml) | DELETE /workspaces/{id}/sessions/{session}: すぐに受け付け、最後の書き込みを待って MindStella のセッションを止める |
| [ワークスペースのクローズ](./IF-531-5.yaml) | POST /workspaces/{id}/close: MindStella のセッションが無いワークスペースの配信元の行を outside_read: false にする |
| [ワークスペースの再オープン](./IF-601-1.yaml) | POST /workspaces/{id}/reopen: クローズしたワークスペースの配信元の行を戻し、クローズ待ちを解く |
| [ワークスペースの削除](./IF-601-2.yaml) | DELETE /workspaces/{id}: クローズしたワークスペースの配信元の行と状態の記録を削除する |
| [ワークスペースの設定の書き換え](./IF-604-1.yaml) | PATCH /workspaces/{id}: ワークスペースの設定・進め方の文書・追加の MCP・プラグインを書き換える |
| [MindStella のセッションの出来事の受け取り](./IF-531-6.yaml) | POST /_admin/sessions/{session}/events: MindStella のセッションのフックが送信する出来事を状態に記録する |
| [MindStella のセッションのフック](./IF-531-7.yaml) | session_hook.py: MindStella のセッションでだけ、フックの出来事を常駐サーバーへ送信し、進め方の文書の場所を注入する |
| [採用する案の切り替え](./IF-489-40.yaml) | adopt: 検討事項の採用する案を 1 つに切り替える |
| [利用者が案を選んだ検討事項の一覧](./IF-722-1.yaml) | user_choices: 利用者が案を選んだ検討事項を、選んだ案つきで返却する |
| [再開の状況](./IF-489-32.yaml) | POST /_admin/sessions/{session}/resume: 起動・再開の契機に、取り込み待ちのスレッド・前回から変わった項目・要見直し・進行中を返す |
| [前回参照した時点の更新](./IF-565-2.yaml) | POST /_admin/sessions/{session}/read_point: 注入を書き終えた後に、前回参照した時点を再開の状況が返した連番へ進める |
| [ワークスペースの点検](./IF-489-26.yaml) | check: スキーマ違反・参照切れ・本文のずれを洗い出す |
| [記録の形式の移行](./IF-489-52.yaml) | migrate: 起動のときにワークスペースのバージョンとプラグインのバージョンを比べ、バージョンごとの手順を当ててバージョンを書き換える |
| [配る書き出し](./IF-489-57.yaml) | export: 描画のライブラリまで中に持つ見るだけの 1 枚の HTML を書き出す |
| [プレビューの URL](./IF-489-17.yaml) | preview_url: ワークスペースを常駐サーバーのポートで配り、URL を返す |
| [プレビューの配信](./IF-489-18.yaml) | GET /w/{workspace}/mindstella.html: プレビューの画面を返す（/w/{workspace}/ はここへリダイレクトする） |
| [SPAの配信](./IF-489-3.yaml) | GET /w/{workspace}/spa/{path}: React のプレビュー（SPA）の index.html と出力の静的なファイルを返す（出力に無いパスは index.html） |
| [記録の取得](./IF-489-51.yaml) | GET /w/{workspace}/api/records: ワークスペースの記録をその場で読んで返す |
| [書き換えの通知](./IF-489-44.yaml) | GET /w/{workspace}/api/events: 書き換えを Server-Sent Events で知らせる |
| [ID の採番](./IF-540-1.yaml) | next_id: 項目を書き込む前に種類ごとの次の ID を返し、予約して並行して取った ID と重ねない |
| [変更の検知](./IF-540-2.yaml) | 変更の検知: 記録の書き換えを前回の中身と比べて履歴と連番に記録し、外部の変更を自動でまとまりにし、重なった ID を知らせる |
| [書き換えのまとまり](./IF-489-43.yaml) | commit: まだまとめていない書き換えを説明つきのまとまりにする |
| [まだまとめていない変更](./IF-489-4.yaml) | pending: 最後のまとまりより後に追加した・変えた項目を返す |
| [設定の更新](./IF-489-55.yaml) | update_settings: 設定のキーを置き換える |
| [レビュー中のコメントの読み取り](./IF-489-23.yaml) | GET /w/{workspace}/api/comments: レビュー中のコメントと下書きをその場で読んで返す |
| [レビュー中のコメントの追加](./IF-489-24.yaml) | POST /w/{workspace}/api/comments: 項目・選んだ箇所へのコメントか項目に紐づかないコメントをレビュー中に溜める |
| [レビュー中のコメントの書き換え](./IF-489-22.yaml) | PATCH /w/{workspace}/api/comments/{id}: レビュー中のコメント 1 件の本文を書き換えるか、箇所を外す |
| [レビュー中のコメントの削除](./IF-489-21.yaml) | DELETE /w/{workspace}/api/comments/{id}: レビュー中のコメント 1 件を削除し、元に戻すための中身を返す |
| [下書きの保存](./IF-489-42.yaml) | PUT /w/{workspace}/api/drafts: コメントの入力欄の下書きを向けた先ごとに保つ |
| [コメントをまとめて送信する](./IF-489-6.yaml) | POST /w/{workspace}/api/comments/send: チェックしたレビュー中の書き込みをスレッドへ移す |
| [案の書き換え](./IF-489-47.yaml) | edit_option: 検討事項の案を記号で指して 1 つ追加する・修正する・削除する |
| [前回読んだ時点からの変更](./IF-489-33.yaml) | changes_since_read: AI が前回読んだ時点より後に追加した・変えた項目を返し、読んだ時点を進める |
| [設定の既定の書き換え](./IF-489-54.yaml) | PUT /w/{workspace}/api/config/display: 見た目の既定と表示する種類の既定を config.yaml に書く |
| [設定の再読み込み](./IF-489-53.yaml) | POST /w/{workspace}/api/config/reload: 手で修正した config.yaml を検査し、通れば配信の設定を差し替える |
| [README の書き出し](./IF-489-2.yaml) | readme: 直下の README.md を起動・接続・エージェントフローの案内・プレビューの一覧に書き直す |
| [スレッドの一覧](./IF-489-8.yaml) | threads: スレッドを状態・タグ・未読・取り込み待ちで絞り、キーだけを返す |
| [スレッドの取得](./IF-489-14.yaml) | thread: スレッド 1 件の書き込みを返し、返した書き込みを AI の既読にする |
| [スレッドの作成](./IF-489-13.yaml) | new_thread: AI が返事を求めるスレッドの作成 |
| [スレッドへの返信](./IF-489-12.yaml) | reply: スレッドへ返信し、要約を書き直して読んだ書き込みを取り込み済みにする |
| [スレッドの状態の書き換え](./IF-489-10.yaml) | set_thread_status: AI がスレッドをクローズにする・オープンに戻す・オープンのまま残すと決める |
| [スレッドの書き換え](./IF-489-9.yaml) | update_thread: 要約とタグを書き換え、読んだ書き込みを取り込み済みにする |
| [スレッドの読み取り](./IF-489-11.yaml) | GET /w/{workspace}/api/threads: スレッドを全て、書き込みと状態の記録ごとその場で読んで返す |
| [画面からのスレッドの状態の書き換え](./IF-489-50.yaml) | PATCH /w/{workspace}/api/threads/{id}: 利用者がスレッドをクローズにするかオープンに戻す |
| [未読へ戻す](./IF-489-46.yaml) | reset_unread.py: 会話を始めるたびにスレッドの書き込みを AI の未読に戻す |
| [画面からのスレッドの既読](./IF-489-49.yaml) | POST /w/{workspace}/api/threads/{id}/seen: 利用者が開いたスレッドの未読の書き込みを利用者の既読にする |
| [保存待ちの編集の読み取り](./IF-489-29.yaml) | GET /w/{workspace}/api/edits: 保存待ちの編集をその場で読んで返す |
| [保存待ちの編集の追加](./IF-489-30.yaml) | POST /w/{workspace}/api/edits: 項目と設定の編集 1 件を保存待ちに溜める（同じキーは書き換える） |
| [保存待ちの編集の取り消し](./IF-489-28.yaml) | DELETE /w/{workspace}/api/edits/{id}: 保存待ちの編集 1 件を外す |
| [保存待ちの編集をまとめて保存](./IF-489-31.yaml) | POST /w/{workspace}/api/edits/save: 保存待ちの編集を 1 回で当て、利用者の書き換えのまとまりにする |
| [文字起こしの可否](./IF-489-41.yaml) | GET /w/{workspace}/api/transcription: 文字起こしを使えるかと理由、用語集のプリセットの候補、ワークスペースの文字起こしの設定を返す |
| [音声の文字起こし](./IF-489-58.yaml) | POST /w/{workspace}/api/transcriptions: 録音した音声を文字起こしのサービスへ渡し、終わるまで待って起こした文字を返す |
| [作業の完了の通知](./IF-568-1.yaml) | 応答の間に AI が書き込んだとき、応答の終わりに Discord へ作業の完了を通知する |
| [停止の通知](./IF-570-1.yaml) | MindStella のセッションが止まったことを記録したとき、Discord へ止まったことと理由を通知する |
| [MindStella のセッションの再起動](./IF-582-1.yaml) | MindStella のセッションを、同じ ID のまま止めて再起動する（API・利用上限・利用枠のしきい値・落ちた後のコメント） |
| [MindStella のセッションの MCP の再接続](./IF-1065-1.yaml) | MindStella のセッション 1 件へ /mcp reconnect all を入力し、MCP サーバーへの再接続の結果を返却する（API・MCP のツール） |
| [落ちたことの見回り](./IF-582-2.yaml) | 起動中の MindStella のセッションを一定の間隔で見回り、落ちていれば記録して通知する |
| [動いていないセッションの見回り](./IF-1086-1.yaml) | 取り込んでいない送信があるのに動いていない MindStella のセッションを一定の間隔で見つけ、通知を入力し直し、動かせなければ Discord へ通知する |
| [許可の確認画面への対応](./IF-1118-1.yaml) | 許可の確認画面で止まった MindStella のセッションを救助エージェントに判断させ、安全な操作は許可して再開し、ほかは Discord へ確認を求める通知を送信する |
| [外の入口の登録の見回り](./IF-937-2.yaml) | 配っているワークスペースの外の入口の登録を一定の間隔で確認し、登録が無ければ起動時のフックを呼び直す |
| [利用枠の見回り](./IF-616-1.yaml) | 起動中の MindStella のセッションが使用中のアカウントの利用枠を一定の間隔で確かめ、しきい値以上なら別のアカウントで再起動する |
| [常駐サーバーの起動時の照合](./IF-605-1.yaml) | 常駐サーバーの起動時に、ID の一覧を再作成し、落ちた MindStella のセッションを記録し、エージェントフローの配信元を再登録する |
| [ワークスペースのファイルの配信](./IF-587-1.yaml) | ワークスペースのファイルのフォルダのファイルを `/files/` の下で配る（範囲の要求に対応） |
| [ワークスペースのテキストの取得](./IF-817-1.yaml) | ワークスペースの docs/・files/ の下のテキストのファイルの本文を `/text/` の下で返却する（取り込みのマーカーの取り込み先） |

<!-- /table -->
