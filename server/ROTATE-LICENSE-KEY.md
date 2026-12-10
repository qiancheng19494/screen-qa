# 授权密钥轮换（双公钥平滑切换）

## 背景

`server/license_priv.json`（RSA 票据签名私钥）曾进入公开仓库，与客户端内置公钥配对，
任何拿到仓库的人都能伪造授权票据。轮换目标：新私钥只存在于服务器，客户端换新公钥，
旧票据/旧私钥逐步淘汰。

## 当前实现（2026-12，已改为平滑切换）

- 服务端 `licsig` 同时认识两把私钥：
  - `old` → `server/license_priv.json`（线上现有私钥）
  - `new` → `server/new-license_priv.json`（服务器上生成，root:600）
  - 由环境变量 `SQA_LICENSE_KEY=old|new` 决定**签发**用哪把；默认 `old`。
- 票据 payload 带 `kid`（old/new/hmac），客户端按 kid 优先、再依次尝试两把公钥。
- 客户端（Windows `licpub.py`、macOS `LicenseTicket.swift`）都内置**两把公钥**，
  过渡期两种票据都能验，升级后不会因服务器切换而掉线。
- 旧客户端（只有旧公钥）在服务器切到 `new` 后验签失败，属于预期。

## 切换步骤

### 1. 服务器准备（只发代码，不改签发）

生产 compose 在 `/srv/sqa/server/`，密钥在 `/srv/sqa/server/secrets/`（不是 `/srv/sqa/secrets`）。

```bash
cd /srv/sqa && sudo git pull --ff-only
cd server
# 新私钥（只放在服务器）
sudo ls -l secrets/new-license_priv.json   # 应为 root:600
grep -n "SQA_LICENSE_KEY" docker-compose.yml
```

确认 compose 同时挂载两把 key：

```yaml
volumes:
  - ./secrets/license_priv.json:/app/license_priv.json:ro
  - ./secrets/new-license_priv.json:/app/new-license_priv.json:ro
environment:
  SQA_LICENSE_KEY: ${SQA_LICENSE_KEY:-old}
```

重启后仍是旧 key 签发：

```bash
sudo docker compose up -d --build
curl -s http://127.0.0.1:8080/api/license/keyid   # 期望 {"kid":"old", ...}
```

### 2. 发布双公钥客户端

- macOS：`screenqabar` 主分支（含两个公钥 DER）重新构建 0.x，安装并确认
  “激活 → 查询 → 离线 7 天”正常。
- Windows：`screen-qa` 主分支（`licpub.py` 含两把公钥）重新打包，安装验证同上。

### 3. 切到新 key（客户端都升级后）

```bash
cd /srv/sqa/server
sudo sed -i 's/^SQA_LICENSE_KEY=.*/SQA_LICENSE_KEY=new/' .env 2>/dev/null || true
# 或在 compose 的 environment 写死 SQA_LICENSE_KEY: new
sudo docker compose up -d
curl -s http://127.0.0.1:8080/api/license/keyid   # 期望 {"kid":"new", ...}
```

验证：管理员新建一个临时码 → 激活 → 票据 payload 的 `kid` 为 `new`；
新客户端能查、旧客户端失败（预期）。

### 4. 回滚

```bash
cd /srv/sqa/server
SQA_LICENSE_KEY=old sudo -E docker compose up -d
```

双公钥客户端在 old 下照常可用；只有旧客户端会恢复可用（同时恢复伪造风险）。

### 5. 收尾（建议 ≥ 30 天后）

- 观察活跃客户端版本，确认已无“只有旧公钥”的版本。
- 从 compose 移除旧私钥挂载，`SQA_LICENSE_KEY` 固定为 `new`，重启。
- 旧私钥留档在离线介质后删除服务器副本。

## 2026-12-10 阶段 1 实际执行记录

- `/srv/sqa` 已 `ff-only` 到 `7d10f38`；新私钥复制到 `/srv/sqa/server/secrets/new-license_priv.json`
（root:600），compose 重建后容器同时挂载 old/new。
- `/api/license/keyid` → `{"kid":"old","kids":["old","new"]}`；`/api/health` ok。
- 容器内新建测试码并激活：正常出票，payload `kid:"old"`。
- 强制 `SQA_LICENSE_KEY=new` 签发的测试票据 payload `kid:"new"`，`licpub.verify_ticket` 校验通过
（返回 `{'ok': True, 'kid': 'new', ...}`），证明双公钥客户端能平滑接收新 key。
- 线上仍是 old 签发；Windows/macOS 旧客户端不受影响。

## 注意

- 私钥不进 git、不进镜像、不贴日志；`secrets/` 已在 `.gitignore`。
- 轮换只保证“以后签发的票据不可伪造”；历史泄露的旧私钥仍能伪造旧票据，
  但双公钥客户端会在切到 new 后拒绝旧票据。
- 若 `new-license_priv.json` 不存在，不要保留 compose 里的挂载行（会挂成目录）；
  服务端会回退 `old` 并在日志里报错。
