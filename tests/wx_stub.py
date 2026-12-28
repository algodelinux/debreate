"""Install a shared wx stub for headless unit tests."""

import sys
import types


def install():
  if getattr(sys.modules.get("wx"), "__debreate_test_stub__", False):
    return

  class _Dummy:
    def __init__(self, *args, **kwargs):
      pass

    def __getattr__(self, name):
      return _Dummy()

    def __call__(self, *args, **kwargs):
      return _Dummy()

  wx = types.ModuleType("wx")
  wx.__file__ = __file__
  wx.__debreate_test_stub__ = True
  wx.__version__ = "4.0.7"
  wx.MAJOR_VERSION = 4
  wx.MINOR_VERSION = 0
  wx.RELEASE_VERSION = 7
  wx.__getattr__ = lambda name: _Dummy if not name.startswith("__") else None
  sys.modules["wx"] = wx

  def submodule(name, **attrs):
    module = types.ModuleType(name)
    module.__getattr__ = lambda attr: _Dummy if not attr.startswith("__") else None
    for key, value in attrs.items():
      setattr(module, key, value)
    sys.modules[name] = module
    return module

  submodule("wx.lib")
  submodule("wx.adv")
  submodule("wx.richtext")
  submodule("wx.svg")
  submodule("wx.html2")
  submodule("wx.lib.scrolledpanel",
      ScrolledPanel=_Dummy, SetupScrolling=lambda *args, **kwargs: None)
  submodule("wx.lib.newevent",
      NewCommandEvent=lambda *args, **kwargs: (0, _Dummy),
      NewEvent=lambda *args, **kwargs: (0, _Dummy))
  submodule("wx.lib.mixins")
  submodule("wx.lib.mixins.listctrl", ListCtrlAutoWidthMixin=_Dummy)


install()
