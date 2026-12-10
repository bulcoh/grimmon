const json = (o, status = 200) =>
  new Response(JSON.stringify(o), { status, headers: { "Content-Type": "application/json" } });

// 거리 이상치 필터: 마지막 갱신 이후 흐른 시간 대비 말이 안 되게 늘어난 거리는 '허용치까지만' 반영 (옛 기록/오프라인 누적은 시간이 흐른 만큼 인정)
const ONLINE_MS = 150000;    // 이 시간(ms) 안에 핑이 온 사람만 접속 중 (핑 60초 간격 + 실패 한두 번 여유)
const RATE_CM_S = 40, SLACK_CM = 3000, FIRST_MAX_CM = 2e6, DAY_MAX_CM = 4e5;
async function clampCm(env, uid, cm, now) {
  const row = await env.DB.prepare("select cm, cm_at from b where uid=?").bind(uid).first();
  if (!row) return Math.min(cm, FIRST_MAX_CM);                         // 처음 오는 uid (기존 로컬 기록이 있을 수 있어 넉넉히)
  if (!row.cm_at) return cm;                                           // 필터 도입 전 기록: 이번 한 번은 그대로 인정하고 기준점을 만듦
  return Math.min(cm, row.cm + Math.max(0, now - row.cm_at) / 1000 * RATE_CM_S + SLACK_CM);
}

// 방(room) 분리: 기존 입장 키(env.ROOM_KEY)는 그대로 "main" 방. 다른 방은 시크릿 ROOMS 에 "이름=키,이름2=키2" 로 추가
function roomOf(req, env) {
  const k = req.headers.get("X-Room") || "";
  if (!k) return null;
  if (env.ROOM_KEY && k === env.ROOM_KEY) return "main";
  for (const p of String(env.ROOMS || "").split(",")) {
    const i = p.indexOf("=");
    if (i > 0 && p.slice(i + 1).trim() === k) return p.slice(0, i).trim() || null;
  }
  return null;
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.headers.get("X-Key") !== env.KEY) return json({}, 403);
    const room = roomOf(req, env);
    if (!room) return json({}, 403);                                                         // 입장 키 (친구들에게만 알려주는 값)
    if (req.method === "GET" && url.pathname === "/auth") return json({ ok: 1 });
    if (req.method === "GET" && url.pathname === "/poll") {        // 꽉 찬 게이지를 누가 눌러줬는지 (읽기 위주라 가벼움)
      const uid = String(url.searchParams.get("uid") ?? "").slice(0, 64);
      const me = await env.DB.prepare("select assist from b where uid=?").bind(uid).first();
      if (me && me.assist) { await env.DB.prepare("update b set assist='' where uid=?").bind(uid).run(); return json({ assist: me.assist }); }
      return json({ assist: "" });
    }

    if (req.method === "GET" && url.pathname === "/live") {         // 지금 접속 중인 친구 uid + 게이지 꽉 참 여부 (읽기 전용, 가벼움. 종료한 친구를 빨리 지우는 용도)
      const uid = String(url.searchParams.get("uid") ?? "").slice(0, 64);
      const { results } = await env.DB.prepare("select uid,gfull,gauge from b where room=? and last_seen>? and uid!=? limit 30").bind(room, Date.now() - ONLINE_MS, uid).all();
      return json(results.map(r => ({ uid: r.uid, full: r.gfull ? 1 : 0, gauge: r.gauge })));
    }
    if (req.method === "GET" && url.pathname === "/fulls") {       // 지금 게이지가 꽉 찬 친구들 (읽기 전용. 눌러줘서 비워진 걸 다른 친구들이 빨리 알아채게)
      const { results } = await env.DB.prepare("select uid,gauge from b where room=? and gfull=1 and last_seen>? limit 30").bind(room, Date.now() - ONLINE_MS).all();
      return json(results);
    }

    if (req.method === "GET" && url.pathname === "/board") {
      const day = url.searchParams.get("day") || "";
      const q = url.searchParams.get("tab") === "today"
        ? env.DB.prepare("select uid,name,cm,grid,gx,day,today from b where room=? and day=? order by today desc limit 50").bind(room, day)
        : env.DB.prepare("select uid,name,cm,grid,gx,day,today from b where room=? order by cm desc limit 50").bind(room);
      const { results } = await q.all();
      return json(results);
    }
    if (req.method === "POST" && url.pathname === "/submit") {
      let d; try { d = await req.json(); } catch { return json({}, 400); }
      const uid = String(d.uid ?? "").slice(0, 64), name = String(d.name ?? "").slice(0, 20);
      const cm = Number(d.cm), grid = String(d.grid ?? ""), day = String(d.day ?? "").slice(0, 10), today = Number(d.today) || 0;
      if (!uid || grid.length !== 1024 || !(cm >= 0 && cm < 1e9)) return json({}, 400);
      if (await env.DB.prepare("select 1 from banned where uid=?").bind(uid).first()) return json({ ok: 1 });  // 차단된 uid는 조용히 무시
      const now = Date.now(), cmc = await clampCm(env, uid, cm, now);
      await env.DB.prepare(
        "insert into b(uid,name,cm,grid,day,today,cm_at,room) values(?,?,?,?,?,?,?,?) on conflict(uid) do update set " +
        "name=excluded.name, cm=max(cm, excluded.cm), grid=excluded.grid, day=excluded.day, today=excluded.today, cm_at=excluded.cm_at, room=excluded.room")
        .bind(uid, name, cmc, grid, day, Math.min(today, DAY_MAX_CM), now, room).run();
      return json({ ok: 1 });
    }
    if (req.method === "POST" && url.pathname === "/ping") {       // 60초마다(게이지 꽉 차면 10초): 내 기록 갱신 + 접속 중인 친구 목록 + 나를 도와준 친구
      let d; try { d = await req.json(); } catch { return json({}, 400); }
      const uid = String(d.uid ?? "").slice(0, 64), name = String(d.name ?? "").slice(0, 20);
      const cm = Number(d.cm), grid = String(d.grid ?? ""), day = String(d.day ?? "").slice(0, 10), today = Number(d.today) || 0, full = d.full ? 1 : 0, gauge = Math.max(0, Number(d.gauge) || 0);
      if (!uid || grid.length !== 1024 || !(cm >= 0 && cm < 1e9)) return json({}, 400);
      if (await env.DB.prepare("select 1 from banned where uid=?").bind(uid).first()) return json({ friends: [], assist: "" });
      const now = Date.now(), cmc = await clampCm(env, uid, cm, now), gridc0 = String(d.gridc ?? ""), gridc = gridc0.length === 1024 ? gridc0 : "";   // 클릭했을 때 모습 (없으면 빈 값)
      const gridf0 = String(d.gridf ?? ""), gridf = gridf0.length === 1024 ? gridf0 : "";
      const gx0 = String(d.gx ?? ""), gx = (gx0.length <= 3075 && /^[0-9a-z.|]*$/.test(gx0) && gx0.split("|").every(x => x.length === 0 || x.length === 1024)) ? gx0 : "";   // 컬러 포함 그림 [기본|클릭|게이지] (컬러가 없으면 빈 값)   // 게이지 꽉 찼을 때 모습 (없으면 빈 값)
      await env.DB.prepare(
        "insert into b(uid,name,cm,grid,day,today,last_seen,gfull,gauge,cm_at,room,gridc,gridf,gx) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?) on conflict(uid) do update set " +
        "name=excluded.name, cm=max(cm, excluded.cm), grid=excluded.grid, day=excluded.day, today=excluded.today, last_seen=excluded.last_seen, gfull=excluded.gfull, gauge=excluded.gauge, cm_at=excluded.cm_at, room=excluded.room, gridc=excluded.gridc, gridf=excluded.gridf, gx=excluded.gx")
        .bind(uid, name, cmc, grid, day, Math.min(today, DAY_MAX_CM), now, full, gauge, now, room, gridc, gridf, gx).run();
      let assist = "";
      const me = await env.DB.prepare("select assist from b where uid=?").bind(uid).first();
      if (me && me.assist) {
        if (full) assist = String(me.assist);
        await env.DB.prepare("update b set assist='' where uid=?").bind(uid).run();
      }
      const { results } = await env.DB.prepare("select uid,name,cm,grid,gfull,gauge,gridc,gridf,gx from b where last_seen>? and uid!=? and room=? limit 30").bind(now - ONLINE_MS, uid, room).all();
      return json({ friends: results, assist });
    }
    if (req.method === "POST" && url.pathname === "/assist") {     // 친구가 꽉 찬 게이지를 대신 눌러줌
      let d; try { d = await req.json(); } catch { return json({}, 400); }
      const target = String(d.uid ?? "").slice(0, 64), name = String(d.name ?? "").slice(0, 12);
      await env.DB.prepare("update b set assist=? where uid=? and gfull=1 and last_seen>? and room=?").bind(name || "친구", target, Date.now() - ONLINE_MS, room).run();
      return json({ ok: 1 });
    }
    if (req.method === "POST" && url.pathname === "/bye") {        // 종료할 때: 즉시 오프라인 처리 (못 보내도 90초 뒤 자동으로 사라짐)
      let d; try { d = await req.json(); } catch { return json({}, 400); }
      await env.DB.prepare("update b set last_seen=0 where uid=?").bind(String(d.uid ?? "").slice(0, 64)).run();
      return json({ ok: 1 });
    }
    return json({}, 404);
  },
};
