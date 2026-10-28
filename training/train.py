"""Train the compact Toguz value evaluator; all targets are finite-search estimates.

The split is by complete game, with duplicate positions removed from validation.
CUDA is required by default so a missing GPU cannot silently change the workload.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import math
import os
import random
import time
from pathlib import Path


def features(s):
    side = int(s['side'])
    pits = s['pits'][side*9:side*9+9] + s['pits'][(1-side)*9:(1-side)*9+9]
    x = []
    for p in pits:
        x.extend((p / 162.0, math.sqrt(p / 162.0)))
    x.extend((s['scores'][side]/162.0, s['scores'][1-side]/162.0))
    for player in (side, 1-side):
        index = int(s['tuzes'][player]) + 1
        x.extend(float(i == index) for i in range(9))
    if len(x) != 56 or any(not math.isfinite(v) for v in x):
        raise ValueError('invalid feature vector')
    return x


def state_key(s):
    a = int(s['side']); b = 1-a
    return tuple(s['pits'][a*9:a*9+9]+s['pits'][b*9:b*9+9]) + (s['scores'][a],s['scores'][b],s['tuzes'][a],s['tuzes'][b])


def read_dataset(paths, seed):
    # Compact typed chunks avoid retaining hundreds of MB of Python feature floats.
    # Float64 targets preserve the original sort order before float32 GPU conversion.
    import numpy as np
    dtype = np.dtype([('x', '<f4', (56,)), ('target', '<f8'), ('heuristic', '<f8'),
                      ('key', '<i2', (22,)), ('validation', '?'), ('side', 'u1'), ('game', '<i4')])
    chunks = []; chunk = np.empty(8192, dtype=dtype); used = 0
    discarded_terminal = 0; games = {}; digest = hashlib.sha256()
    for path in paths:
        with Path(path).open('rb') as source:
            for raw in source:
                digest.update(raw)
                if not raw.strip(): continue
                row = json.loads(raw.decode('utf-8-sig'))
                if 'state' not in row: continue
                group_id = f"{Path(path).name}:{row['game_id']}"
                outcome = row.get('outcome')
                if outcome is not None and row['state']['side'] == 1: outcome = -outcome
                if group_id not in games:
                    games[group_id] = {'index':len(games)}
                games[group_id].update(status=row.get('game_status'), outcome_player0=outcome)
                if abs(float(row['target'])) >= 100000:
                    discarded_terminal += 1; continue
                state = row['state']
                if len(state['pits']) != 18 or sum(state['pits']) + sum(state['scores']) != 162:
                    raise ValueError('invalid state in dataset')
                key = state_key(state)
                if any(not -1 <= value <= 162 or int(value) != value for value in key):
                    raise ValueError('invalid canonical state in dataset')
                group = f"{seed}:{Path(path).name}:{row['game_id']}".encode()
                validation = int.from_bytes(hashlib.sha256(group).digest()[:4], 'little') % 10 == 0
                chunk[used] = (features(state), float(row['target'])/1000.0,
                    float(row['heuristic'])/1000.0, key, validation, int(state['side']), games[group_id]['index'])
                used += 1
                if used == len(chunk):
                    chunks.append(chunk); chunk = np.empty(8192, dtype=dtype); used = 0
    if used: chunks.append(chunk[:used])
    rows = np.concatenate(chunks) if chunks else np.empty(0, dtype=dtype)
    del chunks, chunk
    # Match Python tuple ordering: canonical state, target, heuristic, split flag.
    order = np.lexsort((rows['validation'], rows['heuristic'], rows['target'],
                        *(rows['key'][:,i] for i in range(21,-1,-1))))
    rows = rows[order]; del order
    keys = np.ascontiguousarray(rows['key']).view(np.dtype('V44')).reshape(-1)
    train_mask = ~rows['validation']
    valid_mask = rows['validation'] & ~np.isin(keys, keys[train_mask])
    train = rows[train_mask]; valid = rows[valid_mask]
    if len(train) < 100 or len(valid) < 25:
        raise ValueError(f'Insufficient train/held-out rows: {len(train)}/{len(valid)}')
    return train, valid, {'dataset_sha256': digest.hexdigest(),
        'input_files': [str(Path(p)) for p in paths], 'train_rows': len(train),
        'validation_rows': len(valid), 'excluded_terminal_targets': discarded_terminal,
        'excluded_validation_duplicates': int(rows['validation'].sum()) - len(valid),
        'split': 'SHA256(seed:filename:game_id) modulo 10; validation=0; remove canonical train-state overlap',
        'games':len(games),'terminal_games':sum(g['status']=='terminal' for g in games.values()),
        'truncated_games':sum(g['status']=='truncated' for g in games.values()),
        'outcomes_player0':{str(v):sum(g['outcome_player0']==v for g in games.values()) for v in (-1,0,1)},
        'train_games':len(np.unique(train['game'])),'validation_games':len(np.unique(valid['game'])),
        'train_side_counts':{str(v):int((train['side']==v).sum()) for v in (0,1)},
        'validation_side_counts':{str(v):int((valid['side']==v).sum()) for v in (0,1)}}


def main():
    process_begin = time.perf_counter()
    parser = argparse.ArgumentParser()
    parser.add_argument('--data', nargs='+', required=True)
    parser.add_argument('--out', default='models/value-v1.json')
    parser.add_argument('--epochs', type=int, default=300)
    parser.add_argument('--batch-size', type=int, default=8192)
    parser.add_argument('--lr', type=float, default=0.002)
    parser.add_argument('--seed', type=int, default=20261028)
    parser.add_argument('--device', choices=['cuda', 'cpu'], default='cuda')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--resume', help='Exact continuation on the same dataset/split with optimizer')
    source.add_argument('--warm-start', help='Load best weights only; new data, optimizer and validation selection')
    parser.add_argument('--patience', type=int, default=0, help='Early stop after this many epochs without improvement; 0 disables')
    parser.add_argument('--threads', type=int, default=8)
    args = parser.parse_args()
    if args.epochs < 1 or args.batch_size < 1 or args.patience < 0:
        parser.error('epochs and batch size must be positive')
    # Required for deterministic CUDA BLAS operations.
    os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG', ':4096:8')
    import numpy as np
    import torch
    from torch import nn
    random.seed(args.seed); np.random.seed(args.seed); torch.manual_seed(args.seed)
    torch.set_num_threads(args.threads)
    if args.device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('CUDA unavailable. Install the documented CUDA PyTorch build or explicitly use --device cpu.')
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    device = torch.device(args.device)
    model = nn.Sequential(nn.Linear(56,64), nn.ReLU(), nn.Linear(64,32), nn.ReLU(), nn.Linear(32,1)).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-5)
    start_epoch = 0
    checkpoint = None
    if args.resume:
        checkpoint = torch.load(args.resume, map_location=device, weights_only=True)
        model.load_state_dict(checkpoint['model'])
        optimizer.load_state_dict(checkpoint['optimizer'])
        start_epoch = checkpoint['epoch']
        if 'cpu_rng' in checkpoint: torch.set_rng_state(checkpoint['cpu_rng'].cpu())
        if device.type == 'cuda' and 'cuda_rng' in checkpoint: torch.cuda.set_rng_state(checkpoint['cuda_rng'].cpu())
    if args.warm_start:
        warm = torch.load(args.warm_start, map_location=device, weights_only=True)
        model.load_state_dict(warm.get('best_model', warm['model']))
    load_begin = time.perf_counter()
    train, valid, provenance = read_dataset(args.data, args.seed)
    load_seconds = time.perf_counter()-load_begin
    if checkpoint and (checkpoint.get('dataset_sha256') != provenance['dataset_sha256'] or
                       checkpoint.get('split') != provenance['split'] or
                       checkpoint.get('split_seed', args.seed) != args.seed):
        raise ValueError('Resume requires the same dataset and split; train a fresh candidate for new data.')
    def tensors(rows):
        return tuple(torch.from_numpy(np.ascontiguousarray(rows[field], dtype=np.float32))
                     .to(device).reshape(len(rows), -1) for field in ('x', 'target', 'heuristic'))
    x,y,h = tensors(train); vx,vy,vh = tensors(valid)
    parity_features = valid['x'][:64].tolist()
    del train, valid
    contract = {'implementation_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'batch_size':args.batch_size,'learning_rate':args.lr,'torch':str(torch.__version__),
        'device':str(device),'threads':args.threads,'patience':args.patience,
        'input_names':[Path(p).name for p in args.data]}
    if checkpoint and checkpoint.get('training_contract') != contract:
        raise ValueError('Exact resume requires the same training code/runtime/batch/optimizer settings; use --warm-start instead.')
    if device.type == 'cuda': torch.cuda.synchronize()
    setup_seconds = time.perf_counter()-process_begin
    out = Path(args.out); out.parent.mkdir(parents=True, exist_ok=True)
    history = []
    best = checkpoint.get('best_loss',float('inf')) if checkpoint else float('inf')
    best_epoch = checkpoint.get('best_epoch',start_epoch) if checkpoint else start_epoch
    best_state = checkpoint.get('best_model') if checkpoint else None
    begin = time.perf_counter()
    for epoch in range(start_epoch, start_epoch + args.epochs):
        model.train()
        indices = torch.randperm(len(x), device=device)
        total = torch.zeros((), device=device)
        for off in range(0,len(x),args.batch_size):
            batch = indices[off:off+args.batch_size]
            optimizer.zero_grad(set_to_none=True)
            prediction = model(x[batch])
            loss = nn.functional.smooth_l1_loss(prediction, y[batch], beta=1.0)
            loss.backward(); optimizer.step()
            total.add_(loss.detach(), alpha=len(batch))
        model.eval()
        with torch.no_grad():
            vp = model(vx)
            # One device-to-host transfer per epoch, not one synchronization per batch.
            train_huber, mse, mae = torch.stack((total/len(x), ((vp-vy)**2).mean(),
                                                (vp-vy).abs().mean())).cpu().tolist()
        history.append({'epoch':epoch+1,'train_huber':train_huber,'validation_mse':mse,'validation_mae':mae})
        if mse < best:
            best = mse; best_epoch = epoch+1
            best_state = {k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
        if epoch == start_epoch or (epoch+1)%25 == 0:
            print(json.dumps(history[-1]),flush=True)
        if args.patience and epoch + 1 - best_epoch >= args.patience:
            break
    if device.type == 'cuda': torch.cuda.synchronize()
    train_seconds = time.perf_counter()-begin
    if best_state is None:
        raise RuntimeError('no finite model checkpoint')
    resume_state = {'model':{k:v.detach().cpu().clone() for k,v in model.state_dict().items()},
        'optimizer':optimizer.state_dict(),'epoch':history[-1]['epoch'],
        'best_model':best_state,'best_epoch':best_epoch,'best_loss':best,'cpu_rng':torch.get_rng_state(),
        'dataset_sha256':provenance['dataset_sha256'],'split':provenance['split'],'split_seed':args.seed,
        'training_contract':contract}
    if device.type == 'cuda': resume_state['cuda_rng'] = torch.cuda.get_rng_state()
    model.load_state_dict(best_state)
    with torch.no_grad():
        vp = model(vx)
        blends = {}
        for blend in (0.0,0.25,0.5,0.75,1.0):
            pred = blend*vp+(1-blend)*vh
            blends[str(blend)] = {'mse':float(((pred-vy)**2).mean()),'mae':float((pred-vy).abs().mean())}
    layers=[]
    for layer in model:
        if isinstance(layer,nn.Linear):
            layers.append({'in':layer.in_features,'out':layer.out_features,
                'weights':layer.weight.detach().cpu().tolist(),'bias':layer.bias.detach().cpu().tolist()})
    metadata={**provenance,'architecture':[56,64,32,1],'parameters':sum(p.numel() for p in model.parameters()),
        'seed':args.seed,'epochs':len(history),'requested_epochs':args.epochs,
        'warm_start_sha256':hashlib.sha256(Path(args.warm_start).read_bytes()).hexdigest() if args.warm_start else None,
        'patience':args.patience,'best_epoch':best_epoch,'batch_size':args.batch_size,
        'learning_rate':args.lr,'target':'finite-depth search score / 1000; terminal targets excluded',
        'device':str(device),'gpu':torch.cuda.get_device_name() if device.type=='cuda' else None,
        'torch':torch.__version__,'precision':'float32; deterministic algorithms; TF32 disabled',
        'dataset_load_seconds':load_seconds,'setup_seconds':setup_seconds,'train_seconds':train_seconds,
        'end_to_end_seconds':time.perf_counter()-process_begin,
        'gpu_peak_allocated_bytes':torch.cuda.max_memory_allocated() if device.type=='cuda' else None,
        'training_contract':contract,'elapsed_seconds':time.perf_counter()-begin,'validation_blends':blends,
        'strength_claim':'No playing-strength claim; compare in a separate paired-opening arena.'}
    out.write_text(json.dumps({'format':'toguz-mlp-v1','features':'canonical-56-v1','output_scale':1000,
        'layers':layers,'training':metadata},separators=(',',':')),encoding='utf8')
    report=out.with_suffix('.training.json')
    report.write_text(json.dumps({**metadata,'history':history},indent=2),encoding='utf8')
    torch.save(resume_state,out.with_suffix('.pt'))
    # Independent C++ inference parity data: exported numerical outputs, not labels.
    parity=[]
    with torch.no_grad():
        for i in range(len(parity_features)):
            parity.append({'features':parity_features[i],'raw_output':float(model(vx[i:i+1])[0,0])})
    out.with_suffix('.parity.json').write_text(json.dumps(parity),encoding='utf8')
    print(json.dumps({'model':str(out),'report':str(report),'best_epoch':best_epoch,'validation_blends':blends,'seconds':metadata['elapsed_seconds']}),flush=True)

if __name__=='__main__':
    main()


