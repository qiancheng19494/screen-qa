# 授权密钥轮换（runbook）

## 为什么

`server/license_priv.json`（RSA 票据签名私钥）曾经被提交到公开仓库，且与桌面客户端内置公钥配对。
任何拿到仓库的人都能给任意 `SQA-…` 授权码签发有效票据，所以“一机一码”目前防不住伪造。
轮换后，私钥只存在于服务器，不再进 git。

## 现在的状态（已准备，未切换）

- 线上容器通过 compose 挂载 `server/secrets/license_priv.json` 作为签名私钥
  （见 `docker-compose.yml` 的 `volumes:`；镜像本身不含私钥）。
- 服务器上已生成新密钥对：`/srv/sqa/secrets/new-license_priv.json`（root:600，**不要**提交/外传）。
- 新公钥已写进两个客户端，但只在分支 `security/rotate-license-key` 上：
  - `screen-qa/licpub.py` 的 `PUB_N`
  - `screenqabar/src/LicenseTicket.swift` 的公钥 DER / 注释
- 主分支仍是旧公钥，线上仍是旧私钥，现有客户端不受影响。

## 切换顺序（必须按顺序）

1. **先发新版客户端**：用两个仓库的 `security/rotate-license-key` 分支分别构建
   macOS 菜单栏版（0.9.0+）和 Windows 桌面版，先在自己的机器上对**测试服务器**验证
   “激活 → 查询 → 离线 7 天可用”。确认无误后发布。
2. **备份旧私钥**（服务器上）：

   ```bash
   cd /srv/sqa/server
   sudo cp -p secrets/license_priv.json secrets/old-license_priv.json
   ```

3. **切换新私钥并重启**：

   ```bash
   sudo install -m 600 -o root -g root /srv/sqa/secrets/new-license_priv.json secrets/license_priv.json
   cd /srv/sqa/server && sudo docker compose restart sqa
   ```

4. **验证**：

   ```bash
   # 生成一个临时码 → 激活 → 检查票据第二段是 512 位十六进制（RSA-2048）
   KEY=$(curl -s -X POST -H "X-Admin-Token: $SQA_ADMIN_TOKEN" -H 'Content-Type: application/json' \
     -d '{"days":1,"note":"rotate-check"}' http://127.0.0.1:8080/api/admin/newkey | python3 -c 'import sys,json;print(json.load(sys.stdin)["key"])')
   curl -s -X POST -H 'Content-Type: application/json' \
     -d "{\"key\":\"$KEY\",\"machine\":\"AAAA-BBBB-CCCC-DDDD\"}" \
     http://127.0.0.1:8080/api/license/activate
   ```

   再用新版客户端（或 `licpub.verify_ticket`）验证票据能通过验签；旧版客户端应当验签失败
   —— 这就是预期，提醒用户升级。

5. **回滚**（新版客户端还没铺开时可用）：

   ```bash
   sudo cp -p secrets/old-license_priv.json secrets/license_priv.json
   sudo docker compose restart sqa
   ```

   回滚后旧客户端恢复可用，但伪造风险也回来了。

## 注意

- 切换后旧客户端在下次校验时会失败，**没有灰色过渡期**；先发客户端再切。
- `secrets/` 已在 `.gitignore` 中；不要把私钥拷回仓库，也不要贴进 issue/日志。
- 轮换只解决“以后签发的票据不可伪造”；历史上已泄露的旧私钥仍能伪造旧票据，
  但新客户端只认新公钥，旧票据会在下一次校验时被替换掉。
