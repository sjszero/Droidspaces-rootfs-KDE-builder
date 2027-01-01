#!/usr/bin/env python3
"""Compile production touch state and bridge with the upstream stub-seat fixture."""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tempfile
MAIN = r'''
int main(int argc, char **argv) {
 assert(argc==2);std::string test=argv[1];
 wlserver.mouse_focus_surface=&g_focus_surface;
 wlserver.display=&g_display;wlserver.event_loop=&g_event_loop;
 AnlandTouchState state;
 if(test=="buttons") {
  assert(state.down(1,0x110).edge);assert(!state.down(2,0x110).edge);
  assert(!state.down(1,0x111).accepted);assert(!state.up(1).edge);
  assert(state.up(2).edge);assert(!state.up(2).accepted);assert(state.empty());
 } else if(test=="latch") {
  state.down(1,0x110,true,2,3,4,5);double sx,sy,ox,oy;
  assert(state.transform(1,sx,sy,ox,oy));assert(sx==2&&sy==3&&ox==4&&oy==5);
  assert(state.trackpad(1));assert(state.up(1).button==0x110);
 } else if(test=="focus") {
  state.down(1,0x110);state.reset_pointer_focus();assert(!state.active(1));
  assert(state.down(2,0x110).edge);assert(!state.up(1).edge);assert(state.up(2).edge);
 } else if(test=="passthrough") {
  assert(!state.down(1,AnlandTouchState::Passthrough).edge);
  state.reset_pointer_focus();assert(state.active(1)&&state.passthrough(1));
  assert(!state.up(1).edge);
 } else if(test=="policy") {
  g_backend.m_mode=gamescope::Left;wlserver.mouse_focus_is_steam=true;
  g_bSteamUITouchPassthrough=true;assert(wlserver_touch_mode_for_focus()==gamescope::Passthrough);
  wlserver.mouse_focus_is_steam=false;g_focus_surface_info.xdg_surface=true;
  assert(wlserver_touch_mode_for_focus()==gamescope::Passthrough);
  g_backend.m_mode=gamescope::Disabled;assert(wlserver_touch_mode_for_focus()==gamescope::Disabled);
 } else {
  wlserver_touch_gesture_down(.02,.5,1);wlserver_touch_gesture_motion(.20,.5,1);
  if(test=="multi") {
   wlserver_touch_gesture_down(.5,.5,2);wlserver_touch_gesture_up(1);tick(100);
   std::cout<<"mark second-still-down\n";wlserver_touch_gesture_up(2);
  } else if(test=="cancel") {
   wlserver_touch_gesture_cancel();wlserver_touch_gesture_up(1);
  } else {assert(test=="gesture");wlserver_touch_gesture_up(1);}
  tick(99);std::cout<<"mark grace\n";tick(1);
 }
 std::cout<<"PASS "<<test<<"\n";
}
'''
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gamescope-source',type=Path,required=True)
    parser.add_argument('--anland-source',type=Path,required=True)
    args=parser.parse_args()
    fixture=args.gamescope_source/'tests/test_in_game_swipes.py'
    spec=importlib.util.spec_from_file_location('native_swipe_fixture',fixture)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    code=mod.PRELUDE+chr(10)+(args.anland_source/'producers/gamescope/anland_backend/touch_state.hpp').read_text()+chr(10)+mod.extracted_region((args.gamescope_source/'src/wlserver.cpp').read_text())+chr(10)+MAIN
    with tempfile.TemporaryDirectory() as temp:
        source=Path(temp)/'test.cpp';binary=Path(temp)/'test';source.write_text(code)
        subprocess.run([shutil.which('c++') or 'c++','-std=c++17','-O2','-o',str(binary),str(source)],check=True)
        for case in ['buttons','latch','focus','passthrough','policy','gesture','multi','cancel']:
            result=subprocess.run([str(binary),case],text=True,capture_output=True,check=True,timeout=10)
            lines=result.stdout.splitlines();menus=[v for v in lines if v.startswith('menu ')]
            assert menus==(['menu main'] if case in ['gesture','multi'] else []),(case,lines)
            if menus:
                assert lines.index('mark grace')<lines.index('menu main'),lines
            assert 'PASS '+case in lines,lines
            print('PASS',case)
    print('ANLAND_NATIVE_BRIDGE_OK cases=8 (stub seat/backend, production state and bridge)')
if __name__=='__main__':main()
