## 던전 랭크 관리

관리는 서버(Cloudflare D1)에서 합니다. 터미널에서 cloudflare 폴더 기준으로 아래 명령을 쓰면 됩니다. 웹에서 하려면 Cloudflare 대시보드의 D1 → grimmon-db → Console에 같은 SQL을 넣으면 됩니다.

전체 보기:
npx wrangler d1 execute grimmon-db --remote --command "select uid,name,cm,day from b order by cm desc"

한 명 삭제:
npx wrangler d1 execute grimmon-db --remote --command "delete from b where uid='여기에uid'"

다시 못 올리게 차단: 먼저 아래를 실행한 다음 위의 삭제를 하세요. 차단된 uid는 올려도 조용히 무시됩니다.
npx wrangler d1 execute grimmon-db --remote --command "insert into banned values('여기에uid')"

전체 초기화
npx wrangler d1 execute grimmon-db --remote --command "delete from b"


## 서버 방 분리

이전 버전 앱들은 그대로 접속돼요. 지금 쓰는 입장 키가 "main" 방으로 인식되고, 기존 기록도 전부 main 방에 남아요.
방이 다른 사용자끼리는 랭킹, 친구 목록, 게이지 눌러주기가 섞이지 않아요.

새 방을 만드는 방법은 이래요. 배포 후에 아래 명령을 실행하고,
값을 물어보면 dc2=새입장키를 입력하세요. 여러 개면 dc2=키1,dc3=키2처럼 쉼표로 이어요.

cd ~/downloads/grimmon2/cloudflare
npx wrangler secret put ROOMS

그 키를 다른 디코방 사람들에게 알려주고, 메뉴의 "서버 입장"에 입력하게 하면 돼요. 앱은 같은 것을 써요.

한 사람이 두 방에 동시에 있을 수는 없어요. 사용자 한 명은 방 하나에만 속하고, 입장 키를 바꾸면 그 방으로 옮겨가요. 기록은 그대로 따라가요.