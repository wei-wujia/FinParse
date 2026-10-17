"""Discover all verification modules with bounded diagnostic stack dumps."""
import faulthandler,unittest,time
faulthandler.dump_traceback_later(90,repeat=True)
class Loader(unittest.TestLoader):
    def loadTestsFromModule(self,module,pattern=None):
        print('Collect '+module.__name__,flush=True)
        return super().loadTestsFromModule(module,pattern=pattern)
suite=Loader().discover('tests',pattern='test_*.py',top_level_dir='.')
print('Collected '+str(suite.countTestCases())+' tests',flush=True)
result=unittest.TextTestRunner(verbosity=2).run(suite)
faulthandler.cancel_dump_traceback_later()
raise SystemExit(0 if result.wasSuccessful() else 1)
