export function cardDragFootprint(event,element){
  if(!element)return null;
  const rect=element.getBoundingClientRect();
  return {width:rect.width,height:rect.height,offsetX:Math.max(0,Math.min(rect.width,event.clientX-rect.left)),
    offsetY:Math.max(0,Math.min(rect.height,event.clientY-rect.top))};
}
export function kanbanDropColumn(board,selector,event,footprint){
  if(!board||!footprint)return null;
  const {clientX:x,clientY:y}=event,viewport=board.getBoundingClientRect();
  if(x<viewport.left||x>viewport.right||y<viewport.top||y>viewport.bottom)return null;
  const left=x-footprint.offsetX,top=y-footprint.offsetY;
  const height=Math.min(viewport.bottom,top+footprint.height)-Math.max(viewport.top,top);
  if(height<=0)return null;
  let best=null,bestArea=0,bestHasPointer=false;
  for(const column of board.querySelectorAll(selector)){
    if(column.parentElement!==board)continue;
    const rect=column.getBoundingClientRect();
    const overlap=Math.min(viewport.right,rect.right,left+footprint.width)-Math.max(viewport.left,rect.left,left);
    const area=Math.max(0,overlap)*height,hasPointer=rect.left<=x&&x<=rect.right;
    if(area>bestArea||(area===bestArea&&area>0&&hasPointer&&!bestHasPointer)){
      best=column;bestArea=area;bestHasPointer=hasPointer;
    }
  }
  return best;
}

