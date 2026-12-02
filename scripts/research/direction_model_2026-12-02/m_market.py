"""Market's own guess at each decision time: research P = last trade at the 600/300/120/60/30 s checkpoints;
recorded markets = order book at that moment (mid if two-sided)."""
import json, os, numpy as np
root = os.environ.get('KBOT_DATA', os.path.expanduser('~/mnt/KalshiBTCTrader/data'))
F = np.load('m_feat.npz'); tick = list(F['tick']); taus = list(F['taus']); cl = F['cl']
idx = {t: i for i, t in enumerate(tick)}
MP = np.full((len(taus), len(tick)), np.nan)
for ln in open(f'{root}/kalshi/checkpoint_trades/KXBTC15M.jsonl'):
    r = json.loads(ln); i = idx.get(r['ticker'])
    if i is None or r.get('yes_price') is None or r['offset_s'] not in taus: continue
    if F['split'][i] != 'P': continue
    MP[taus.index(r['offset_s']), i] = float(r['yes_price'])
for i, t in enumerate(tick):
    if F['split'][i] != 'E' or not os.path.exists(f'mk/{t}.npz'): continue
    top = np.load(f'mk/{t}.npz')['top']
    if len(top) == 0: continue
    top = top[np.argsort(top[:,0], kind='stable')]
    for j, tau in enumerate(taus):
        k = np.searchsorted(top[:,0], cl[i] - tau*1000, side='right') - 1
        if k < 0: continue
        b, a = top[k,2]/1000, top[k,4]/1000
        MP[j, i] = (b + a)/2 if (b >= 0 and a >= 0) else (a if a >= 0 else b)
np.save('m_market.npy', MP)
print('market prices available per tau (P / E):', {tau: (int(np.sum(~np.isnan(MP[j]) & (F['split']=='P'))), int(np.sum(~np.isnan(MP[j]) & (F['split']=='E')))) for j, tau in enumerate(taus)})
