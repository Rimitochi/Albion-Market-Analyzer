"""Data fidelity, original icon shapes and responsive catalogue metadata."""
import os
import sys
import unittest
from PIL import Image
import avalon as av
from avalon_details import detail_sections, detail_flags, glyph, flow_positions

class DetailsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.catalog=av.read_catalog()

    def test_example_data(self):
        sections=detail_sections(self.catalog['fieitesunavtum'])
        self.assertEqual([s.title for s in sections],['Grandes','Pequenos','Baús','DGs'])
        self.assertEqual([e.text for e in sections[0].entries],['1 Fibra'])
        self.assertEqual([e.text for e in sections[1].entries],['2 Minério'])
        self.assertEqual([e.text for e in sections[2].entries],['1 Azul','1 Verde','0 Grupo ×4','0 Dourado'])
        self.assertEqual([e.text for e in sections[3].entries],['0 Solo','3 Grupo','0 Raid'])
        self.assertEqual([e.muted for e in sections[2].entries],[False,False,True,True])
        other=detail_sections(self.catalog['soritosavamsum'])
        self.assertIn('1 Grupo ×4',[e.text for e in other[2].entries])

    def test_count_consistency_all_maps(self):
        for row in self.catalog.values():
            sections=detail_sections(row)
            for section,k in zip(sections[:2],('big','small')):
                total=sum(int(e.text.split()[0]) for e in section.entries if not e.muted)
                self.assertEqual(total,len(row['spots'][k]),row['name'])
            for section,k in zip(sections[2:],('chests','dungeons')):
                for entry in section.entries:
                    self.assertEqual(int(entry.text.split()[0]),row[k][entry.icon],(row['name'],entry.icon))

    def test_unknown_is_not_zero_and_capture_flags(self):
        sections=detail_sections({'name':'Novo-Mapa','tier':'?'})
        self.assertTrue(sections[0].entries[0].muted)
        self.assertEqual(sections[0].entries[0].text,'Desconhecido')
        self.assertTrue(all(e.text.startswith('—') for s in sections[2:] for e in s.entries))
        self.assertEqual(detail_sections({'spots':{'big':[]}})[0].entries[0].text,'Nenhum')
        flags=detail_flags({'type':'TUNNEL_HIDEOUT','brecilien':1},{'captures':2,'last_capture':'2027-01-01T08:00:00'})
        self.assertEqual([e.icon for e in flags],['camera','shelter','compass'])
        self.assertIn('2 capturas',flags[0].text)
        self.assertIn('2027-01-01',flags[0].text)

    def test_glyphs_are_transparent_cached_and_different(self):
        kinds=('ore','wood','fiber','hide','rock','blue','green','four','yellow','solo','group','raid',
               'camera','shelter','compass','notes','original','online','back','trash','unknown','empty')
        samples=[]
        for kind in kinds:
            icon=glyph(kind,22);self.assertEqual(icon.size,(22,22))
            self.assertEqual(icon.mode,'RGBA');self.assertEqual(icon.getpixel((0,0))[3],0)
            self.assertIs(glyph(kind,22),icon)
            self.assertIsNotNone(icon.getbbox())
            samples.append(icon.tobytes())
        self.assertEqual(len(set(samples)),len(kinds))

    def test_wrap_at_narrow_widths(self):
        sizes=[91,110,94,88,126,104,87]
        for width in (180,260,360,500,720):
            slots=flow_positions(width,sizes)
            for index,(x,r,w) in enumerate(slots):
                self.assertLessEqual(x+w,width)
                if index:
                    px,pr,pw=slots[index-1]
                    if r==pr:self.assertGreaterEqual(x,px+pw)
                    else:self.assertEqual(x,0)

    @unittest.skipUnless(sys.platform=='win32' or os.getenv('DISPLAY'),'Interface Tk')
    def test_map_info_and_toolbar_at_two_widths(self):
        import tkinter as tk
        from avalon_details import MapInfo,IconBank,ActionBar
        from unittest.mock import Mock
        root=tk.Tk()
        try:
            icons=IconBank(root);info=MapInfo(root,icons,'#d8b995');info.pack(fill='x')
            original=tk.BooleanVar(root,value=False);action=Mock()
            bar=ActionBar(root,icons,original,action,(
                ('online','Fonte online',action),('notes','Notas e tiers',action),
                ('back','Catálogo',action),('trash','Descartar print',action)))
            bar.pack(fill='x')
            row=self.catalog['fieitesunavtum']
            for width in (330,760):
                root.geometry(f'{width}x500');root.update()
                info.show(row,{'captures':1,'last_capture':'2027-01-01','notes':'Nota curta para teste.'})
                bar.reflow();root.update_idletasks()
                bounds=info.bbox('all')
                self.assertLessEqual(bounds[2],info.winfo_width()+2)
                self.assertLessEqual(bounds[3],info.winfo_height()+2)
                for widget in bar.widgets:
                    self.assertLessEqual(widget.winfo_x()+widget.winfo_width(),bar.winfo_width()+1)
                strings=[info.itemcget(i,'text') for i in info.find_all() if info.type(i)=='text']
                self.assertIn('Fieites-Unavtum',strings)
                self.assertIn('T6',strings)
                self.assertIn('2 Minério',strings)
                self.assertIn('3 Grupo',strings)
            bar.widgets[1].invoke();action.assert_called_once()
            info.show(heading='Revisar captura',message='Confirme a imagem.')
            strings=[info.itemcget(i,'text') for i in info.find_all() if info.type(i)=='text']
            self.assertIn('Revisar captura',strings)
            self.assertNotIn('3 Grupo',strings)
        finally:root.destroy()

if __name__=='__main__':unittest.main()
