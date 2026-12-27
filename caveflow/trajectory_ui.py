"""Non-destructive desktop review of camera trajectories."""
import json
from pathlib import Path
from queue import SimpleQueue, Empty
from threading import Thread

from .launcher import TEAL, INK, WHITE, PAPER, DIM, FONT
from .trajectory_review import analyse


class Trajectories:
    def __init__(self, app):
        self.app = app
        tk, ttk = app.tk, app.ttk
        top = self.top = tk.Toplevel(app.root)
        top.title("CaveFlow · Camera trajectories")
        top.configure(bg=PAPER)
        top.geometry(f"{min(top.winfo_screenwidth()-40,1000)}x{min(top.winfo_screenheight()-80,695)}")
        top.minsize(720,500)
        self.paths = [None,None]
        self.labels = []
        self.data = None
        self.pending = False
        self.flags = tk.BooleanVar(top,False)
        bar = app.frame(top, INK)
        bar.pack(fill='x')
        app.label(bar,'Camera trajectories',15,WHITE,True).pack(side='left',padx=16,pady=10)
        self.export = app.button(bar,'Save report',self.save)
        self.export.pack(side='right',padx=12)
        self.export.configure(state='disabled')
        self.run = app.button(bar,'Check poses',self.start,TEAL,WHITE)
        self.run.pack(side='right')
        self.rocks=app.button(bar,'Check features',lambda:self.start(True),TEAL,WHITE)
        self.rocks.pack(side='right',padx=5)
        body = app.frame(top,PAPER)
        body.pack(fill='both',expand=True,padx=14,pady=10)
        app.label(body,'Choose a COLMAP model folder or ordered CSV. A second model must use matching photo paths.',10,DIM).pack(anchor='w')
        for k,title in enumerate(('First model','Comparison')):
            row = app.frame(body)
            row.pack(fill='x',pady=3)
            app.label(row,title,10,INK,True).pack(side='left',padx=8)
            if k:
                app.button(row,'Clear',lambda:self.set_path(1,None)).pack(side='right')
            for kind in ('CSV','Folder'):
                btn = app.button(row,kind,lambda i=k,t=kind:self.pick(i,t),PAPER)
                btn.pack(side='right',padx=3,pady=3)
            label = app.label(row,'Optional' if k else 'Required',10,DIM)
            label.pack(side='left',fill='x',expand=True,padx=8)
            self.labels.append(label)
        self.summary = app.label(body,'',10,INK,True)
        self.summary.configure(justify='left',wraplength=880)
        self.summary.pack(fill='x',pady=5)
        line = app.frame(body,PAPER)
        line.pack(fill='x')
        self.count = app.label(line,'',10,TEAL,True)
        self.count.pack(side='left')
        ttk.Checkbutton(line,text='Flagged only',variable=self.flags,command=self.refresh).pack(side='right')
        self.canvas = tk.Canvas(body,bg=INK,height=140,highlightthickness=0)
        self.canvas.pack(fill='x',pady=4)
        self.canvas.bind('<Configure>',lambda e:self.draw())
        self.canvas.bind('<Button-1>',self.select)
        box=app.frame(body)
        box.pack(fill='both',expand=True)
        widths=self.widths=[('Photo',220),('Step ratio',88),('Turn',74),('Angle error',94),('Held error',85),('Review',230)]
        self.table=ttk.Treeview(box,columns=list(range(6)),show='headings',selectmode='browse',height=6)
        for j,(label,width) in enumerate(widths):
            self.table.heading(j,text=label)
            self.table.column(j,width=width,minwidth=45,stretch=True,anchor='w' if j in (0,5) else 'center')
        self.table.tag_configure('flag',foreground='#8e350c',background='#fff1dd')
        scroll=ttk.Scrollbar(box,command=self.table.yview)
        self.table.config(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.table.pack(side='left',expand=True,fill='both')
        self.table.bind('<<TreeviewSelect>>',lambda e:self.draw())
        self.detail=app.label(body,'',10,DIM)
        self.detail.pack(fill='x',pady=4)
        self.reset()

    def reset(self):
        self.data=None
        self.export.config(state='disabled')
        self.summary.config(text='Single model checks assume regular capture. Flags invite inspection. No geometry changes.')
        self.count.config(text='No results yet')
        self.refresh()

    def set_path(self,i,path):
        if self.pending:
            return
        self.paths[i]=Path(path) if path else None
        self.labels[i].config(text=('…'+str(path)[-54:] if len(str(path))>55 else str(path)) if path else 'Optional')
        self.reset()

    def pick(self,i,kind):
        from tkinter import filedialog as fd
        if self.pending:
            return
        path=(fd.askdirectory(parent=self.top,mustexist=True) if kind=='Folder' else
              fd.askopenfilename(parent=self.top,filetypes=[('Ordered camera poses','*.csv')]))
        if path:
            self.set_path(i,path)

    def start(self,natural=False):
        if self.pending:
            return
        if not self.paths[0]:
            self.summary.config(text='Select a first model or camera CSV.')
            return
        if natural and (not self.paths[0].is_dir() or self.paths[1]):
            self.summary.config(text='Check features needs one COLMAP folder. Clear the comparison first.')
            return
        self.reset()
        self.pending=True
        self.run.config(state='disabled')
        self.rocks.config(state='disabled')
        self.summary.config(text='Predicting each feature from other views…' if natural else
                            'Reading poses and checking the two ends of each stream…')
        queue=SimpleQueue()
        args=tuple(self.paths)

        def worker():
            try:
                if natural:
                    from .natural_review import analyse as features
                    queue.put(features(args[0]))
                else:
                    queue.put(analyse(*args))
            except Exception as exc:
                queue.put(str(exc))

        def poll():
            try:
                answer=queue.get_nowait()
            except Empty:
                self.top.after(80,poll)
                return
            self.pending=False
            self.run.config(state='normal')
            self.rocks.config(state='normal')
            if isinstance(answer,str):
                self.summary.config(text='Could not finish review. '+answer)
                return
            self.display(answer)

        Thread(target=worker,daemon=True).start()
        self.top.after(80,poll)

    def display(self,result):
        self.data=result
        self.export.config(state='normal')
        n=len(result['rows'])
        natural=result.get('kind')=='natural'
        for i,(label,_) in enumerate(self.widths):
            self.table.heading(i,text=('Photo','Tested','Stable','Median px','P90 px','Review')[i] if natural else label)
        if natural:
            self.count.config(text=f"{result['flagged']} of {n} flagged   ·   {result['tested']:,} predictions")
            self.summary.config(text=f"{result['stable']:,} stable tracks of {result['eligible']:,} eligible"
                                 f"   ·   {result['repeated']:,} ambiguous tracks excluded. Select a photo for overlap.")
            self.refresh()
            return
        a,b=result['unmatched']
        self.count.config(text=f"{result['flagged']} of {n} flagged   ·   Unmatched {a} / {b}")
        info=result['summary']
        text='Step length relative to stream median. Stops, gaps and changes of speed can trigger flags.'
        if result['paired']:
            if 'insufficient' in info:
                text='Insufficient baseline. '+info['insufficient']
            else:
                f,r=info['forward'],info['reverse']
                text=(f"Median held error   {f['median']:.2f}% forward   ·   {r['median']:.2f}% reverse"
                      f"   ·   Scale change {info['scale_change']:+.2f}%")
                if f['weak'] or r['weak']:
                    text+='   ·   Weak geometry'
            text+='\n'+('Review scale drift. ' if info.get('review_scale') else '')+'Position uses reference span. Neither solution is assumed correct.'
        self.summary.config(text=text)
        self.refresh()

    def refresh(self):
        self.table.delete(*self.table.get_children())
        self.detail.config(text='')
        if self.data:
            for i,row in enumerate(self.data['rows']):
                if self.flags.get() and not row['reasons']:
                    continue
                def field(key,unit):
                    return '—' if row.get(key) is None else f'{row[key]:.2f}'+unit
                if self.data.get('kind')=='natural':
                    self.table.insert('','end',iid=str(i),tags=('flag',) if row['reasons'] else (),
                        values=(row['photo'],row['tested'],row['stable'],field('median_px',''),
                                field('p90_px',''),', '.join(row['reasons'])))
                    continue
                self.table.insert('','end',iid=str(i),tags=('flag',) if row['reasons'] else (),
                    values=(row['photo'],field('ratio','×'),field('turn_deg','°'),field('angle_deg','°'),
                            field('held_percent','%'),', '.join(row['reasons'])))
        self.draw()

    def draw(self):
        canvas=self.canvas
        canvas.delete('all')
        if not self.data:
            return
        natural=self.data.get('kind')=='natural'
        paired=self.data.get('paired',False)
        rows=self.data['rows']
        key='angle_deg' if paired else 'turn_deg'
        values=[r['stable' if natural else key] or 0 for r in rows]
        limit=max(1 if natural else 10 if paired else 45,max(values))
        width=max(canvas.winfo_width()-52,1)
        canvas.create_text(9,14,text=('Stable features' if natural else 'Orientation disagreement' if paired else 'Turn between photos')+
                           '   ·   select a column to inspect a photo',anchor='w',fill=WHITE)
        canvas.create_text(6,34,text=f'{limit:.0f}'+('' if natural else '°'),anchor='w',fill=WHITE)
        points=[]
        selected=self.table.selection()
        for i,r in enumerate(rows):
            x=42+i*width/max(1,len(rows)-1)
            y=122-88*values[i]/limit
            if i and r['stream']!=rows[i-1]['stream']:
                canvas.create_line(x,28,x,125,fill='#71838a',dash=(3,4))
                points=[]
            if points:
                canvas.create_line(*points,x,y,fill='#71d8bc')
            points=[x,y]
            if r['reasons']:
                canvas.create_oval(x-3,y-3,x+3,y+3,fill='#ffc076',outline='')
            if str(i) in selected:
                canvas.create_line(x,26,x,130,fill=WHITE)
                ratio = f"   ·   Five steps {r['five_step_ratio']:.2f}×" if 'five_step_ratio' in r else ''
                self.detail.config(text=r['photo']+'   ·   '+(', '.join(r['reasons']) or 'No flags')+ratio)
                if natural:
                    partners='   ·   '.join(f"{p['photo']} ({p['shared']} shared)" for p in r['partners'])
                    self.detail.config(text=f"{r['cells']}/9 cells   ·   "+(partners or 'No stable partner'),
                                       wraplength=max(600,width-10))
        if paired:
            y=122-88*self.data['angle_limit']/limit
            canvas.create_line(42,y,width+42,y,dash=(4,3),fill='#d4b888')

    def select(self,event):
        if not self.data:
            return
        n=len(self.data['rows'])
        idx=round((event.x-42)*(n-1)/max(1,self.canvas.winfo_width()-52))
        k=str(max(0,min(n-1,idx)))
        if not self.table.exists(k):
            self.flags.set(False)
            self.refresh()
        self.table.selection_set(k)
        self.table.see(k)

    def save(self):
        from tkinter.filedialog import asksaveasfilename
        if not self.data:
            return
        suggested='Natural-features.json' if self.data.get('kind')=='natural' else 'Trajectory-review.json'
        name=asksaveasfilename(parent=self.top,defaultextension='.json',initialfile=suggested)
        if name:
            try:
                with Path(name).open('x',encoding='utf8') as f:
                    json.dump(self.data,f,indent=2,allow_nan=False)
                self.detail.config(text='Saved '+name)
            except OSError as exc:
                self.detail.config(text='Choose a new file. '+str(exc))
