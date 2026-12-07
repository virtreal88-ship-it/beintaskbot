import {useRef} from 'react';

const interactive = 'button,a,input,select,textarea,label,[role="button"],[contenteditable="true"]';
const scope = () => {
  const member=window.tenantProfileSnapshot?.member;
  return JSON.stringify([member?.tenant_id,member?.telegram_id]);
};
const isControl = event => {
  const control=event.target.closest?.(interactive);
  return !!control && event.currentTarget.contains(control);
};
// Keep the whole card tappable without stealing embedded controls or opening after a drag.
export function useDealCardActivation(onOpen) {
  const gesture = useRef({point:null, moved:false, until:0, mouse:null, recovered:null});
  return id => ({
    role:onOpen ? 'group' : undefined,
    tabIndex:onOpen ? 0 : undefined,
    onPointerDown(event) {
      const mouse=event.pointerType==='mouse';
      gesture.current.point=mouse?null:{x:event.clientX,y:event.clientY};
      gesture.current.recovered=null;
      gesture.current.mouse=mouse&&event.button===0&&!isControl(event)
        ?{id,pointerId:event.pointerId,scope:scope(),surface:event.currentTarget,x:event.clientX,y:event.clientY,at:Date.now()}:null;
      gesture.current.moved=false;
      gesture.current.until=0;
    },
    onPointerMove(event) {
      const point=gesture.current.point;
      if(point&&Math.hypot(event.clientX-point.x,event.clientY-point.y)>8)gesture.current.moved=true;
    },
    onPointerUp(event) {
      if(gesture.current.moved)gesture.current.until=Date.now()+350;
      gesture.current.point=null;
      const pressed=gesture.current.mouse;
      gesture.current.mouse=null;
      // A fresh board snapshot can move this deal to a new React column and
      // replace the pressed DOM node. Chromium then sends no click to the new
      // card. Recover only a short primary mouse press on the same deal.
      if(!onOpen||event.pointerType!=='mouse'||event.button!==0||event.defaultPrevented||isControl(event)
        ||!pressed||pressed.scope!==scope()||pressed.id!==id||pressed.pointerId!==event.pointerId||pressed.surface.isConnected
        ||Date.now()-pressed.at>700||Date.now()<gesture.current.until
        ||Math.hypot(event.clientX-pressed.x,event.clientY-pressed.y)>8)return;
      gesture.current.recovered=id;
      onOpen(id);
    },
    onPointerCancel(event) { gesture.current.point=null;gesture.current.mouse=null;if(event.pointerType!=='mouse')gesture.current.until=Date.now()+350; },
    onDragStartCapture() {gesture.current.mouse=null;gesture.current.until=Date.now()+350;},
    onDragEndCapture() {gesture.current.until=Date.now()+350;},
    onClick(event) {
      if(event.detail>0&&gesture.current.recovered===id){gesture.current.recovered=null;return;}
      if(!onOpen||event.defaultPrevented||Date.now()<gesture.current.until||isControl(event))return;
      onOpen(id);
    },
    onKeyDown(event) {
      if(onOpen&&event.target===event.currentTarget&&['Enter',' '].includes(event.key)) {
        event.preventDefault();onOpen(id);
      }
    },
  });
}
