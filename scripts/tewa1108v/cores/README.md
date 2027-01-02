# 1108V 官方三核心独立产物与受限离线安装器

本目录只负责三个官方核心的固定版本 ARM64 打包与显式、离线的单核心安装/回退。产物**永不放进 FIT**，不包含 LuCI/rpcd/UCI 控制文件、订阅、节点、凭据或任何个人数据，也不修改工作流、Makefile、`install.sh`（split 根目录）或 CI 配置。

## 1. 与控制中心一致的固定约定

- 目标核心目录（`CORES`）：`/usr/libexec/tewa-cores`
- 二进制文件名（与 `etc/init.d/tewa-*` 和 `manager.sh` 完全一致）：
  - 组件 ID `mihomo` → `mihomo`（版本参数 `-v`）
  - 组件 ID `mosdns` → `mosdns`（版本参数 `version`）
  - 组件 ID `adg` → `AdGuardHome`（版本参数 `--version`）
- 版本记录文件：`$CORES/<binary>.tag`，首行写带 `v` 的版本 tag（如 `v1.19.36`），与 `manager.sh` 的 `first_line "$bin.tag" = "$tag"` 判断一致。
- 回退备份：沿用 `$bin.old` 和 `$bin.old.tag`（`manager.sh` 的 `replace_binary rollback` 可直接识别），离线安装器额外写 `$bin.old.sha256` 用于回退前防篡改校验。
- 固定路径常量：`BASE=/etc/tewa-center`、`CORES=/usr/libexec/tewa-cores`、`RUN=/var/run/tewa-center`；安装器**不读取**同名环境变量覆盖、不改 UCI `tewa_acl`/`tewa_center`、不写配置、不启动或重启服务、不接管或释放接管。

## 2. 锁定版本与来源（`lock.json`）

`lock.json` 只记录稳定版（`vX.Y.Z`，非 draft、非 prerelease），不使用 `latest`：

| 组件 | 官方仓库 | 版本 tag | commit（源码固定） | 官方 ARM64 资产 | 资产大小（字节） | 资产 SHA-256（GitHub 资产 digest） |
|---|---|---|---|---|---:|---|
| mihomo | `MetaCubeX/mihomo` | `v1.19.36` | `d3dadabf36a8bc9b957f3b023e2b41d47cc17cd0` | `mihomo-linux-arm64-v1.19.36.gz` | 22864950 | `8ded8c0519e8c10cecdc0e41f1317e798c47947f7337c91a562600ab3ce60925` |
| mosdns | `IrineSistiana/mosdns` | `v5.3.4` | `b7323188bab1ea742538aeccb31b692bc4967d1b` | `mosdns-linux-arm64.zip` | 6591859 | `82d80a1a21606fca0bc6b65ac6f90d30cff6bb4a19a6ab6a246cf247dbb78bc0` |
| adg | `AdguardTeam/AdGuardHome` | `v1.0.3` | `7c3f460f922741e5482748d1cfa09d2bee9623f1`（tag 对象 `9da8da8343c1a2bb9ec8a8c1420a58a5b10bc204`） | `AdGuardHome_linux_arm64.tar.gz` | 11733598 | `87ccc0d235f4d6b1746ca173d4df9e6badda0a03ff91c499c4bf6d2df78cee45` |

解压后二进制本身也独立固定在 `lock.json`（`binary_size` 与 `binary_sha256`），而不只校验压缩包：

- `mihomo`：63,111,294 字节，SHA-256 `12cbf5bb870769a50ca876c75220569ccb415e2aac1c2a0c23c289a1a5c778f5`
- `mosdns`：17,891,512 字节，SHA-256 `5e651992dbec784df43e0e483428319b0f2892f5fadfd4e39a1462a5d62cb495`
- `AdGuardHome`：33,685,664 字节，SHA-256 `4c1dc3218e64f3a7436d17d15645f6617198a03cd911ccb6bdcaf43765afa001`

源码、许可证与 provenance 边界：

- 每个组件记录 `source_url`（固定 commit 的 tree 页）与 `source_archive_url`（`https://github.com/<repo>/archive/<commit>.tar.gz`）。
- 三核心许可证均为 GPL-3.0-only。官方许可证原文随仓库放在 `licenses/` 并在构建时按 `lock.json` 中固定大小与 SHA-256 校验；MosDNS 与 ADG 还额外抽取已验证官方压缩包内自带的 `LICENSE` / `./AdGuardHome/LICENSE.txt` 交叉比对字节完全一致。
- 清单中的 URL 均为固定 HTTPS，构建器拒绝 `latest`、查询参数、userinfo、非 HTTPS 或非白名单下载主机重定向。仅重定向到 GitHub 官方 release-assets 附件路径时允许临时签名参数，不保存或记录参数。SHA-256 来自同一 GitHub 发布元数据并额外锁定解压后二进制摘要，用于固定版本与防传输/篡改损坏；**同源摘要不是第三方独立签名**，也不替代 GPG 信任根验证（ADG 包内另有 `AdGuardHome.sig`，本工具未强制 GPG 验证）。

## 3. 构建器接口（Python 标准库，无第三方依赖）

```sh
python3 -B build.py --output DIR [--lock PATH] [--cache DIR] [--offline] [--archive [ARCHIVE_PATH]]
```

- `--output DIR`（必填）：生成 bundle 目录。若目录不存在则创建；拒绝符号链接目录与文件系统根目录。不清理或覆盖目录内白名单外的用户文件，覆盖同名受管文件前拒绝符号链接/目录。
- `--lock PATH`：默认脚本同目录 `lock.json`。严格校验 schema、固定组件集合（只能 `mihomo`、`mosdns`、`adg`）、官方仓库/资产名/二进制名/版本参数契约、tag 语义版本格式、40 位 commit、固定 HTTPS URL 与许可证哈希。
- `--cache DIR`：可选压缩资产缓存目录。命中时仍完整核对 `asset_size` 与 `asset_sha256`；下载只在校验通过后原子替换缓存文件。
- `--offline`：完全禁止网络访问，只使用 `--cache` 中已通过摘要校验的压缩包。适合离线复现与 CI 缓存模式。
- `--archive`（可不带值）：额外生成确定性 `.tar.gz` 与同名 `.sha256`（格式 `<hex>  <归档文件名>`，可直接 `sha256sum -c`）。不带路径时写到 `<output>.tar.gz`。归档路径**不能位于 bundle 输出目录内部**，构建前即检查。

GitHub Actions 可直接这样调用（接入工作流由 lead 负责）：

```sh
python3 scripts/tewa1108v/cores/build.py \
  --output "$RUNNER_TEMP/tewa-cores-bundle" \
  --cache "$RUNNER_TEMP/tewa-cores-cache" \
  --archive artifacts/tewa-cores-linux-arm64.tar.gz
```

构建器的下载与解包安全边界：

- 只用标准库 `urllib` 发 HTTPS GET，`ProxyHandler({})` 显式禁用环境代理与系统代理，不读取 `~/.curlrc`、netrc、token 或 GitHub 凭据，日志只打印公开的组件名、tag、二进制 SHA-256 与输出路径（打印错误不含响应头/凭据）。
- 下载严格限制大小、核对 `Content-Length`（若服务端给出）与 SHA-256；传输使用校验证书的默认 TLS 上下文。
- **绝不使用 `extractall` / `extract` 或按压缩包内路径写文件**：
  - `.gz`（Mihomo）：用 `zlib.decompressobj(16+MAX_WBITS)` 流式解出单成员，拒绝拼接多成员、`unused_data` 尾随数据与超限输出。
  - `.zip`（MosDNS）：遍历成员并拒绝 `..`/绝对路径/反斜杠/盘符、重复规范化成员、加密成员、符号链接成员与未知压缩方法；只读目标 `mosdns` 成员到 EOF（触发 CRC 校验）。
  - `.tar.gz`（ADG）：规范化 `./` 后精确匹配唯一 `AdGuardHome/AdGuardHome`，拒绝任何非普通文件/目录类型（符号链接、硬链接、设备、FIFO 等）、重复路径与超限条目；只流式读取该成员。
- 校验 ELF64、小端、`ET_EXEC` 或 `ET_DYN`、`e_machine=183`（`EM_AARCH64`），并核对 `binary_size` 和 `binary_sha256`。任一组件失败即退出非零、删除本次暂存目录中的已知文件后 `rmdir` 空目录，不留下半成品 bundle。

### bundle 目录固定 11 个文件

```
mihomo  mosdns  AdGuardHome
licenses/mihomo.LICENSE  licenses/mosdns.LICENSE  licenses/AdGuardHome.LICENSE
README.txt              # 中文来源与使用说明（含精确 commit 与 URL）
install.list            # 每行 5 个单空格分隔字段: 组件 二进制名 tag 字节数 sha256（固定 3 行）
manifest.json           # 紧凑规范 JSON（sort_keys、无时间戳），记录 lock_sha256 与各文件 sha256/size/mode
manifest.sha256         # <sha256(manifest.json)>  manifest.json（sha256sum -c 兼容）
SHA256SUMS              # 其余 8 个文件 + manifest.json 共 9 行的 sha256sum 清单
```

确定性：manifest 不含时间戳；`tar.gz` 内固定顶层目录 `tewa-cores-bundle/`、固定成员顺序、`mtime=0`、`uid=gid=0`、`uname=gname=""`、USTAR 格式、`gzip mtime=0` 与空文件名，二进制 `0755`、其余 `0644`。相同 `lock.json` 和相同输入资产产生逐字节一致的 bundle 与归档（`test_02` 与真实构建复验均比对字节相等）。

## 4. 离线安装器接口（独立 ash POSIX 脚本，不进 FIT）

文件：`cores/install.sh`（通过 `sh -n` 与 `dash -n` 语法检查，也在 `dash` 与 `sh` 下实测）。

```sh
sh install.sh --bundle DIR (--core mihomo|mosdns|adg|all) [--core ...] (--verify | --install | --rollback) [--stage DIR]
```

- `--bundle DIR`（必填）：**已解压**的本地 bundle 目录（例如含 `install.sh` 的拷贝旁或绝对路径目录）。安装器不解压 tar/zip/gz 归档；请在可信机器上先核对 `tewa-cores-linux-arm64.tar.gz.sha256` 再解压传输。
- `--core`：必须显式给出，至少一次；可重复 `--core mihomo --core adg` 选择多个核心，或 `--core all` 安装全部三个（`all` 只是三者并集，等价幂等）。未指定 `--core` 或传未知名字退出码 `2`。
- 动作三选一：`--verify`（只校验 bundle 及所选核心大小/SHA-256/ELF，不写目标、不需要 root/ARM64）、`--install`、`--rollback`。参数错误退出 `2`，安全/校验/环境拒绝退出 `1`。
- `--stage DIR`：仅用于离线覆盖层准备与跨平台测试。必须已存在、非 `/`、与 bundle 互不包含，所有路径组件经规范化为同一物理路径后比较。`--stage` 模式把目标映射为 `<DIR>/usr/libexec/tewa-cores`，跳过 root/aarch64/OpenWrt/进程检查与目标二进制执行（ARM64 二进制不能在 x86 主机执行），但仍执行全部 bundle、哈希、大小、权限位（group/other 不可写）、ELF aarch64、低空间与自有 `.cores-install.lock` 锁检查（跳过实机共享 flock 与 `flock` 工具要求）。**实机安装不要使用 `--stage`。**

### 实机安装/回退前提条件（缺一不可，缺一即拒绝且不改动现有核心）

- ARM64 OpenWrt（`id -u` = 0、`uname -m` 为 `aarch64`/`arm64`、存在 `/etc/openwrt_release`）。
- BusyBox 工具：`sha256sum`、`awk`、`df`（`df -Pk`）、`wc`、`dd`、`tr`、`ls`（`ls -ldn`/`ls -1A`）、`mkdir`、`rmdir`、`rm`、`cp`、`mv`、`chmod`、`pidof` 以及 `od`（无 `od` 时用 `hexdump`）。实机模式额外要求 `flock`（BusyBox `flock` applet 或独立 `flock` 包，控制中心本身也要求 `flock`）；无需 `unzip`/`tar`/`python`。`$RUN`（`/var/run/tewa-center`）只检查自身非符号链接，不对祖先做 `assert_no_symlink_chain`，因此 OpenWrt 上 `/var` 指向 `/tmp` 的符号链接不受影响。
- 已先人工撤销接管并停止所选核心：不存在 `/var/run/tewa-center/attached`，`pidof <进程名>` 无进程，`/etc/init.d/tewa-<组件> running` 非运行中（与 `manager.sh` 的服务判定一致）。安装器绝不替用户停服务或开激光/接管网络。
- 锁互斥（双锁并存）：
  1. 自有 CLI 锁：在 `$RUN/.cores-install.lock` 用 `mkdir` 原子抢锁（写 `owner` 记录 PID）；退出时只删除自己创建的锁文件并 `rmdir` 自己拿到的锁目录。已存在的锁（包括空目录残留）一律拒绝且不触碰。
  2. 实机共享中心锁（`--stage` 模式跳过）：在实机安装/回退时额外执行 `exec 9>"$RUN/lock"` + `flock -n 9`（与控制中心 `run_locked` 和 guard tick 完全同一把非阻塞锁）。`flock` 缺失、`$RUN/lock` 为符号链接或非普通文件、或锁已被占用时一律立即拒绝且不改动核心；FD 9 一直保持到进程退出（覆盖暂存、二进制自检、统一提交与回退恢复全过程），不删除 `$RUN/lock` 文件本身。

### root 控制的 bundle 路径与权限要求

- 实机模式下 bundle 文件与目录属主必须是 `root`（uid 0），bundle 目录本身及全部 11 个文件不得 group/other 可写（拒绝 `chmod 777`/`775`/`666`）。
- 从输入路径逐级拒绝符号链接组件（不静默跟随），规范化后每个严格祖先目录必须是普通目录、非符号链接、非 group 可写；若 other 可写必须带 sticky 位（因此 root 拥有的标准 `/tmp` `1777` 可作祖先，而普通 `777` 父目录拒绝）。实机下严格祖先目录同样要求 uid 0。
- bundle 根目录**恰好**只有固定的 9 个根条目（无多余隐藏文件），`licenses/` 恰好 3 个固定许可证文件；`manifest.sha256` 与 `SHA256SUMS` 先做严格字段、64 位小写十六进制、固定文件名白名单、无重复、固定行数校验，再执行 `sha256sum -c`（防 `--checkpoint-action` 或路径参数注入）。
- 二进制哈希双重核对：`sha256sum -c SHA256SUMS` 与 `install.list` 内的 `binary_sha256` 独立一致后才认可，再独立做 ELF aarch64 检查。因此只篡改二进制并重算 `SHA256SUMS`（或连 `manifest.json` 一起重算但 `install.list` 不一致）都会被拒绝；即便重算全部内部清单，非 ARM64 ELF 也会被拒。

### 空间检查、原子替换、幂等与回退

- 目标空间检查：对 `$CORES` 所在文件系统执行 `df -Pk`，可用 KiB 必须不少于：所选**待更新**核心新二进制 KiB + 已有旧二进制备份副本 KiB + 1024 KiB 固定余量（相同 sha+tag 幂等跳过的核心不计入需求）。回退也检查目标空间（待复制 `.old` 大小 KiB + 1024 KiB）。空间不足在写入任何 `.new` 暂存文件前失败。
- 先暂存后提交（消除 bundle→target TOCTOU）：所有待更新二进制先复制到 `$CORES/.<binary>.new.$$` 并 `chmod 755`；直接对**目标文件系统上的暂存副本**重新校验 SHA-256、大小与 ELF 头；实机模式下再用**由组件 ID 硬编码**的版本命令（绝不用清单字符串当命令执行）自检：`mihomo -v`、`mosdns version`、`AdGuardHome --version`，限制 CPU 秒数并要求输出包含 `${tag#v}`。任何一步失败都不动现有二进制。
- 统一提交：全部暂存和旧二进制备份副本（`.old.tmp.$$` 及哈希/tag 临时文件）准备好后才原子 `mv`；保留已有 `$bin` 到 `.old`、旧 sha 到 `.old.sha256`、旧 tag 到 `.old.tag`，再原子替换 `$bin` 和 `$bin.tag`。若提交中途异常，尝试恢复本次已替换二进制文件的核心，并清理本次临时文件（只按具体文件名 `rm -f` 和 `rmdir`，无通配符删除、无递归删除）。
- 幂等：若目标二进制当前 SHA-256 与目标相同且 `.tag` 等于目标 tag，直接报告“已是相同版本，跳过”，不触碰二进制、`.tag` 或 `.old`（保留原有回退点）。若内容相同只是 `.tag` 缺失/不同，只原子修复 `.tag`，不覆盖 `.old`。
- 回退（`--rollback`）：按显式 `--core` 回退单层 `.old`。优先要求 `.old.sha256` 存在且与 `.old` 实际 SHA-256 一致（防止篡改备份）；若来自 `manager.sh` 在线更新创建的 `.old` 而没有 `.old.sha256`，则要求 `.old.tag` 存在且 `.old` 通过 ELF aarch64 检查。回退同样拒绝接管/运行中/并发锁和低空间。回退采用**非破坏复制**覆盖当前二进制（保留 `.old`），所以重复执行回退是幂等的，不会像来回互换那样二次执行翻转版本。全新安装（此前无旧二进制）没有旧版本可回退，此时 `--rollback` 明确报错且不删除现有核心。
- 不自动启动：安装或回退后请自行核对配置兼容再显式启动对应服务。ADG 大版本升级可能迁移 `/etc/tewa-center/adg` 数据格式，回退二进制**不会**回退数据格式；回退 ADG 前请自行备份该目录。

### 与在线 `manager.sh` 更新的关系

现有 `manager.sh`（由 lead 负责）面向在线检查 GitHub `latest` 并下载。本离线工具是它的独立补充：版本预先固定、SHA-256 固化在 `lock.json` 与离线包内，不依赖路由器访问 GitHub API。安装器写入的 `.tag`/`.old`/`.old.tag` 与 `manager.sh` 相互兼容；对无 `.old.sha256` 的 `manager.sh` 备份回退时按上述兼容规则校验。使用任一路径升级前仍须先撤销接管、停止对应服务。

## 5. 离线测试与证伪检查

```sh
python -B test_cores.py -v
```

- 自包含、纯离线：测试夹具自己生成 128 KiB 级别的合成 ELF64 AArch64 文件和对应 `.gz`/`.zip`/`.tar.gz` 资产，写入临时 `lock` 与 `--cache` 目录后走 `--offline` 构建，绝不访问网络或设备。
- 清理严格遵守项目红线：不使用 `shutil.rmtree`、不使用 `TemporaryDirectory` 自动清理、不使用 `rm -rf`；每个测试目录由 `WhitelistTree` 只按白名单具体文件名 `os.unlink`、再对空目录 `os.rmdir`，遇到白名单外残留文件直接报错而不是强删。
- 覆盖的关键证伪点：
  1. `lock` 拒绝 `latest` URL、HTTP URL、带查询参数 URL、预发布 tag、短 commit、`..` 许可证路径和改名二进制（非离线模式下也立即在联网前失败）。
  2. 压缩包哈希正确但解压二进制哈希不符、拼接多成员 gzip、x86_64 ELF（`e_machine=62` 且压缩包和二进制哈希全部同步改对）均被拒绝。
  3. ZIP `../` 路径逃逸、ZIP 符号链接目标、tar `../`、tar 符号链接目标、tar `./` 规范化重复成员、压缩包内许可证与锁定许可证不一致均被拒绝且不把成员名落盘。
  4. 安装器拒绝：单字节篡改；只改 `SHA256SUMS` 绕过一层清单但过不了 `install.list` 固定哈希；**全部内部哈希同步重算但内容不是 ELF** 的 bundle；额外多余文件；篡改后的 `.old` 回退备份。
  5. mock `df` 把可用空间压到 500 KiB 时安装器拒绝且不写 `.new`/`.old`、现有二进制字节不变（并配高空间 mock 对照组证明失败确由低空间引起）；预先放置他人锁目录（含 `owner`）时拒绝且不删除他人文件。
  6. Windows 无 symlink 权限时用 bash 包装器精确模拟内建 `[ ! -L ]` 对路径组件返回假（测试 `test_13`）验证符号链接拒绝分支；真实 `os.symlink` 用例（`test_12`）在 Linux 下实跑，在禁止创建 symlink 的 Windows 环境明确记为 skipped。
  7. `test_14` 覆盖实机共享中心锁契约与行为：提取 `install.sh` 真实锁函数在 dash/sh 下验证 `--stage` 完全跳过 `flock`、实机缺 `flock` 拒绝、`flock -n 9` 忙锁竞争拒绝、`$RUN/lock` 为非普通文件或符号链接拒绝（且不跟随创建目标）、双锁获取成功后 FD 9 保持打开且 `$RUN/lock` 不被删除；并静态断言 `acquire_center_lock` 在暂存/提交前调用、不对 `$RUN` 祖先执行符号链接链检查（兼容 `/var -> /tmp`）。

## 6. 最强反例与剩余限制（诚实边界）

- **最强反例（同权 root 篡改整个 bundle 并同步更新全部清单）**：bundle 的防篡改锚点是“root 控制的本地 bundle 目录”（uid 0、非 group/other 可写、无符号链接路径）。如果攻击者已经能以 root 身份改写 bundle 目录里的二进制并同时重算 `install.list`、`manifest.json`、`manifest.sha256` 与 `SHA256SUMS`，离线 SHA256 清单无法识别这种自洽重写（它只能防止传输损坏、单点篡改与低权限用户修改 root 不可写文件）。生产使用必须核对归档来自可信构建者、传输后经 root 拷入私有目录。
- 同源摘要不是独立密码学签名；未强制验证 GPG 签名或第三方证明（attestation）。
- 安装器不做服务启动、配置语法兼容检查（除二进制 `--version`/`-v`/`version` 自检外）或 ADG 数据迁移/回退；这些属于操作员显式步骤。
- 本任务未在 TEWA-1108V 实机上执行安装或启动三个核心；已在 Windows 上用 dash/sh/bash 对真实官方 bundle 做过 bundle 校验与临时 `--stage` 完整安装/幂等/回退流程验证（真实 ARM64 二进制的版本自检只在实机 `--install` 分支运行，未在 x86 主机伪造运行结果）。
