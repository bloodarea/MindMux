接入新应用（adapter v1）
========================

1. 在 adapters 目录下新建一个子目录，目录名就是 adapter id（例如 myapp）。
   规则：^[a-z0-9][a-z0-9_-]{0,31}$；以 _ 开头的目录会被忽略（例如本 _template）。
2. 在该目录放入 adapter.json 与 backend 脚本（如 backend.ps1），backend 必须位于本目录内。
3. 点击主界面的「重新扫描」，完成后会出现新的应用标签。

adapter.json 字段
-----------------
必填：
  schema    固定为 1
  id        与目录名一致
  name      显示在标签与头部胶囊中的应用名
  backend   相对本目录的后台脚本路径（文件必须存在，不得越界）
可选：
  subtitle    副标题（显示在工具栏说明里）
  description 应用说明
  accent      强调色 #RRGGBB（选中标签的底色）
  itemNoun    实例的称呼，如“账号”“工作区”；用于新建按钮、默认名称与空状态
  order       排序号（小的在前，默认 100）

后台契约（与内置 ChatGPT 适配器的 launcher.ps1 相同）
----------------------------------------------------
程序按如下方式调用（隐藏窗口、不弹控制台）：

  pwsh -NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass ^
       -File <本目录>\<backend> -Action <action> -Root <该适配器的数据目录> [-Name <id>]

  -Root 由程序按适配器解析：默认 %LOCALAPPDATA%\MultiOpen\profiles\<id>；
  环境变量 MULTIOPEN_ROOT 存在时为 <MULTIOPEN_ROOT>\<id>。
  action: doctor | list | prepare | launch | stop | remove
  launch 另带 -VerifySeconds 50；测试环境变量 MULTIOPEN_TEST_MINIMIZE=1 时再带 -Minimized。

  * doctor  -> {ok:true, action:'doctor', packageInstalled, packageVersion, root, rootAscii,
                inPackageLaunchAvailable, isolationHooksFound, warnings:[]}
  * list    -> {ok:true, action:'list', root, profiles:[{name, running, pid|null, loggedIn}]}
  * prepare (-Name id) -> {ok:true, action:'prepare', name}
  * launch  (-Name id) -> {ok:true, action:'launch', name, status:'started'|'already-running', pid, verified}
  * stop    (-Name id) -> {ok:true, action:'stop', name, status:'stopped'|'not-running', stopped}
  * remove  (-Name id) -> {ok:true, action:'remove', name, status:'recycled'}
  失败：退出码 1，stdout 最后一行 JSON {ok:false, action, errorCode, error}。

界面只展示：数据目录 <Root> 下「id 形如 acc-<6位hex>、且目录内存在 profile.json」的受管实例。
prepare 成功后界面会在 <Root>\<id>\profile.json 写入 {label, created}；删除由 remove 负责。
