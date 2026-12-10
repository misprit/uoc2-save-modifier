"""uoc2-save-modifier 的自动化测试。

用**标准库 unittest**（内置解释器没有 pip，装不了 pytest，也不想为此多背一个依赖）。

在项目根目录运行：

    python\\python.exe -m unittest discover -s tests -t .

或直接双击 / 调用：

    run_tests.bat
"""

#: U109：备份存档改放 `<修改器目录>/bak/` ⇒ 测试期间**不要**把备份写进仓库，
#: 统一指到一个临时目录（个别断言确切路径的测试会自己覆盖它）。
import os as _os
import tempfile as _tempfile

import atexit as _atexit

if "UOC2_MODIFIER_HOME" not in _os.environ:
    _runtime = _tempfile.TemporaryDirectory(prefix="uoc2_test_program_")
    _os.environ["UOC2_MODIFIER_HOME"] = _runtime.name
    _atexit.register(_runtime.cleanup)

#: 备份目录 = **本次测试进程专属**的临时目录，进程退出即删（判据是归零）。
#:
#: ⚠️ **必须强制覆盖，不能用 `setdefault`**：`tools/release_check.py` 的
#: 「真实存档演练」会把自己的临时目录写进 `UOC2_BAK_DIR`，它起的测试子进程
#: 继承 `os.environ` ⇒ 这里若不覆盖，整套测试的备份会写进那个**已被它自己的
#: finally 删掉**的路径并把目录重建出来 ⇒ 永久残留。
#:
#: ⚠️ **不能是固定路径**：备份名只由存档名决定（`writer._next_free` 找第一个
#: 空位、绝不覆盖），而上千个用例的 fixture 都叫 `s.usg` ⇒ 固定目录会让全部
#: 备份落进同一条 `s_BACKUP_N` 链且从不清理（实测涨到 16261 份 / 2.84 GB）。
_bak = _tempfile.TemporaryDirectory(prefix="uoc2_test_bak_")
_os.environ["UOC2_BAK_DIR"] = _bak.name
_atexit.register(_bak.cleanup)
