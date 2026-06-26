# DCU Wiring Extract API 部署

## 前置
- Python 3.11
- Redis 6+（建议本机 systemd 起）
- 网络可达 litellm 代理

## 一次性安装

```bash
sudo useradd -r -s /bin/false dcu
sudo mkdir -p /opt/dcu-extract-api /etc/dcu-extract-api /var/log/dcu-extract-api
sudo chown -R dcu:dcu /opt/dcu-extract-api /var/log/dcu-extract-api
git clone <repo> /opt/dcu-extract-api
cd /opt/dcu-extract-api
python3.11 -m venv .venv
.venv/bin/pip install -r dcu_extract_api/requirements.txt
sudo cp deploy/env.example /etc/dcu-extract-api/env
sudo vi /etc/dcu-extract-api/env  # 填真值
sudo cp deploy/dcu-extract-api.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dcu-extract-api
```

## 验证

```bash
curl http://localhost:8000/healthz
```

## 关键约束

**不要把 systemd 里的 `--workers 1` 改成更大的值**——会触发并发失控（详见 spec §1）。
要扩并发：编辑 /etc/dcu-extract-api/env 把 DCU_PDF_CONCURRENCY 调高。

## 升级
```bash
cd /opt/dcu-extract-api
git pull && .venv/bin/pip install -r dcu_extract_api/requirements.txt
sudo systemctl restart dcu-extract-api
# 启动钩子自动 reap 跑中 job，标 WORKER_DIED，总项目按 retriable=true 重传
```

## 用户态部署（无 sudo 环境）

适用于开发环境、容器、共享主机等没有 root 权限、无法用系统级 systemd 的场景。
开发环境实测确认本仓库可在用户态完整跑通（Redis + API 全部跑在 `$HOME` 下）。

### Redis 用户态安装

把 Redis 编译安装到 `~/.local/`，不进系统目录：

```bash
mkdir -p ~/.local/src && cd ~/.local/src
curl -sLO https://download.redis.io/redis-stable.tar.gz
tar xzf redis-stable.tar.gz && cd redis-stable
make -j$(nproc) PREFIX=$HOME/.local install
mkdir -p ~/.local/redis/{data,run,logs}
```

### Redis 配置

写到 `~/.local/redis/redis.conf`（把 `<user>` 换成实际用户名，或直接用绝对路径）：

```
port 6379
bind 127.0.0.1
dir /home/<user>/.local/redis/data
logfile /home/<user>/.local/redis/logs/redis.log
pidfile /home/<user>/.local/redis/run/redis.pid
daemonize yes
maxmemory 256mb
maxmemory-policy allkeys-lru
appendonly no
save ""
protected-mode yes
```

### 启动与验证 Redis

```bash
~/.local/bin/redis-server ~/.local/redis/redis.conf
~/.local/bin/redis-cli ping   # 期望输出 PONG
```

### 启动 API 进程

不走系统 systemd，二选一：

**方案 A：简易 nohup（重启不自动起，适合临时测试）**

```bash
nohup /path/to/.venv/bin/uvicorn dcu_extract_api.main:create_app --factory \
    --host 127.0.0.1 --port 8000 --workers 1 \
    >/tmp/uvicorn.log 2>&1 &
```

**方案 B：user-level systemd（推荐，掉电/退出自动拉起）**

把 unit 文件放到 `~/.config/systemd/user/dcu-extract-api.service`，基于 `deploy/dcu-extract-api.service` 改造：

- 去掉 `User=dcu`（user-level systemd 自动以当前用户运行）
- 把 `WorkingDirectory` 改成 `%h/cl`（`%h` = 用户 home）
- 把 `EnvironmentFile` 改成 `%h/.config/dcu-extract-api/env`
- 删掉 `Requires=redis-server.service`（用户态 redis 是独立后台进程，不归此 unit 管）
- `ExecStart` 里的 `.venv/bin/uvicorn` 路径换成 `%h/cl/.venv/bin/uvicorn`

启用：

```bash
mkdir -p ~/.config/dcu-extract-api
cp deploy/env.example ~/.config/dcu-extract-api/env
vi ~/.config/dcu-extract-api/env  # 填真值
systemctl --user daemon-reload
systemctl --user enable --now dcu-extract-api
```

如果希望用户登出后服务继续跑，需要 `loginctl enable-linger <user>`（这一步通常要管理员）。
