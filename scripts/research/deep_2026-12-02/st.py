import pickle,glob
for f in sorted(glob.glob('top/state_*.pkl')):
    s=pickle.load(open(f,'rb')); print(f, s['next'])
