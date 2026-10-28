"""Local board for the native engine; Python standard library only."""
import json, subprocess, sys, threading, queue
from pathlib import Path
from dataclasses import asdict
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'research'/'experiments'))
import reference as rules

class Board:
    def __init__(self, window):
        self.w=window; window.title('Тогуз коргоол — локальный нейродвижок');window.geometry('1030x560')
        self.state=rules.initial();self.process=None;self.busy=False;self.events=queue.Queue();self.alive=True
        self.human=tk.IntVar(value=0);self.seconds=tk.StringVar(value='1');self.neural=tk.BooleanVar(value=True)
        self.status=tk.StringVar(value='Ваш ход. Нажмите на свою лунку.')
        top=ttk.Frame(window,padding=12);top.pack(fill='x')
        ttk.Label(top,text='Вы играете:').pack(side='left')
        ttk.Radiobutton(top,text='первыми',variable=self.human,value=0).pack(side='left')
        ttk.Radiobutton(top,text='вторыми',variable=self.human,value=1).pack(side='left')
        ttk.Label(top,text='   Секунд на ход:').pack(side='left')
        ttk.Combobox(top,textvariable=self.seconds,values=['0.2','1','3','10'],width=5,state='readonly').pack(side='left')
        ttk.Checkbutton(top,text='Нейросеть',variable=self.neural).pack(side='left',padx=12)
        ttk.Button(top,text='Новая партия',command=self.new).pack(side='right')
        self.canvas=tk.Canvas(window,bg='#162b29',highlightthickness=0);self.canvas.pack(fill='both',expand=True,padx=12,pady=8)
        self.canvas.bind('<Button-1>',self.click);self.canvas.bind('<Configure>',lambda e:self.draw())
        lower=ttk.Frame(window,padding=12);lower.pack(fill='x')
        ttk.Button(lower,text='Сохранить',command=self.save).pack(side='left')
        ttk.Button(lower,text='Загрузить',command=self.load).pack(side='left',padx=8)
        ttk.Label(lower,textvariable=self.status,wraplength=740).pack(side='left',padx=12)
        window.protocol('WM_DELETE_WINDOW',self.close);window.after(50,self.poll)
        self.start_engine();self.draw()
    def start_engine(self):
        if self.process:self.process.terminate()
        exe=ROOT/'bin'/'toguz.exe';model=ROOT/'models'/'value-v1.json'
        args=[str(exe),'serve','--depth','30']
        if model.exists():args+=['--model',str(model),'--blend','1.0']
        else:self.neural.set(False)
        self.process=subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def draw(self):
        c=self.canvas;c.delete('all');width=max(c.winfo_width(),900);height=max(c.winfo_height(),330)
        self.boxes={};step=(width-70)/9
        c.create_text(width/2,30,text=f'Казаны: игрок 0 — {self.state.scores[0]}    |    игрок 1 — {self.state.scores[1]}',fill='#fff4d5',font=('Segoe UI',18,'bold'))
        for row,side in enumerate((1,0)):
            y=height*(.34 if row==0 else .73)
            for j in range(9):
                local=8-j if side==1 else j;i=side*9+local;x=35+step*(j+.5);r=min(step*.42,43)
                owner=rules.tuz_owner(self.state,i);active=side==self.state.side==self.human.get() and self.state.pits[i]>0 and not self.busy
                color='#ba984b' if owner is not None else '#3d7765' if active else '#263e3a'
                c.create_oval(x-r,y-r,x+r,y+r,fill=color,outline='#e8cd87' if active else '#73958a',width=2)
                c.create_text(x,y,text=('ТУЗ' if owner is not None else str(self.state.pits[i])),fill='white',font=('Segoe UI',19,'bold'))
                c.create_text(x,y+r+17,text=str(local+1),fill='#c3d9d1',font=('Segoe UI',11))
                self.boxes[i]=(x-r,y-r,x+r,y+r)
            c.create_text(22,y,text=str(side),fill='white',font=('Segoe UI',12))
    def click(self,event):
        if self.busy or self.state.side!=self.human.get() or rules.terminal(self.state) is not None:return
        for i,(x0,y0,x1,y1) in self.boxes.items():
            if x0<=event.x<=x1 and y0<=event.y<=y1 and i in rules.legal(self.state):
                self.state=rules.move(self.state,i);self.after_move();break
    def after_move(self):
        self.draw();out=rules.terminal(self.state)
        if out is not None:
            self.status.set('Ничья.' if out==0 else ('Победил игрок 0.' if out==1 else 'Победил игрок 1.'));return
        if self.state.side!=self.human.get():self.think()
        else:self.status.set('Ваш ход. Нажмите на свою лунку.')
    def think(self):
        self.busy=True;self.status.set('Движок думает…');self.draw()
        request={'state':asdict(self.state),'depth':30,'time_ms':int(float(self.seconds.get())*1000),'neural':self.neural.get()}
        def run():
            try:
                self.process.stdin.write(json.dumps(request)+'\n');self.process.stdin.flush();line=self.process.stdout.readline()
                if not line:raise RuntimeError('Движок остановился: '+self.process.stderr.read())
                self.events.put(json.loads(line))
            except Exception as e:self.events.put({'error':str(e)})
        threading.Thread(target=run,daemon=True).start()
    def poll(self):
        try:
            r=self.events.get_nowait();self.busy=False
            if 'error' in r:messagebox.showerror('Ошибка движка',r['error']);self.status.set('Ошибка. Начните новую партию.')
            else:
                self.state=rules.move(self.state,r['global_move']);self.after_move()
                if rules.terminal(self.state) is None:self.status.set(f'Ваш ход. Движок: лунка {r["move"]}, глубина {r["depth"]}, {r["time_ms"]:.0f} мс. Оценка не является доказательством.')
                self.draw()
        except queue.Empty:pass
        if self.alive:self.w.after(50,self.poll)
    def new(self):
        if self.busy:return
        self.state=rules.initial();self.after_move()
    def save(self):
        if self.busy:return
        p=filedialog.asksaveasfilename(defaultextension='.json',filetypes=[('Позиция','*.json')])
        if p:Path(p).write_text(json.dumps(asdict(self.state),indent=2),encoding='utf8')
    def load(self):
        if self.busy:return
        p=filedialog.askopenfilename(filetypes=[('Позиция','*.json')])
        if p:
            try:
                s=json.loads(Path(p).read_text(encoding='utf-8-sig'));state=rules.State(tuple(s['pits']),tuple(s['scores']),tuple(s['tuzes']),s['side']);rules.validate(state);self.state=state;self.after_move()
            except Exception as e:messagebox.showerror('Некорректная позиция',str(e))
    def close(self):
        self.alive=False
        if self.process:self.process.terminate()
        self.w.destroy()
if __name__=='__main__':
    w=tk.Tk()
    try:Board(w);w.mainloop()
    except Exception as e:messagebox.showerror('Ошибка запуска',str(e));w.destroy()
