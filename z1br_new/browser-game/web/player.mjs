// Pure movement state, independent of rendering. Y is the player's feet.
// Native stamina resource capacity is 600 (server/resources1315.cjs).
// Speeds, gravity and drain rates remain browser tuning, not recovered client constants.
export const PHYSICS=Object.freeze({standing:1.8,crouching:1.1,staminaMax:600,step:.35});
export function createPlayer(spawn){return {x:spawn[0],y:spawn[1],z:spawn[2],vy:0,grounded:false,health:100,stamina:PHYSICS.staminaMax,height:PHYSICS.standing,exhausted:false};}
export function stepPlayer(p,input,dt,world){
 dt=Math.min(.025,Math.max(0,dt));if(p.health<=0)return;
 if(input.crouch)p.height=PHYSICS.crouching;
 else if(p.height<PHYSICS.standing){
  const ceiling=world.ceiling?.(p.x,p.z,p.y+p.height-.01,PHYSICS.standing-p.height+.03);
  if(!Number.isFinite(ceiling)||ceiling>=p.y+PHYSICS.standing+.01)p.height=PHYSICS.standing;
 }
 if(p.stamina<=0)p.exhausted=true;else if(p.stamina>=120)p.exhausted=false;
 const moving=Math.hypot(input.x,input.z)>0,sprint=input.sprint&&moving&&p.height===PHYSICS.standing&&!p.exhausted;
 p.stamina=Math.max(0,Math.min(PHYSICS.staminaMax,p.stamina+(sprint?-60:36)*dt));
 const speed=p.height<PHYSICS.standing?2:sprint?6.5:3.8;
 const length=Math.hypot(input.x,input.z)||1;
 const dx=input.x/length*speed*dt,dz=input.z/length*speed*dt;
 // Axis-separated movement allows sliding along walls instead of sticking.
 for(const axis of [0,1]){
  if((axis===0?dx:dz)===0)continue;
  const x=p.x+(axis===0?dx:0),z=p.z+(axis===1?dz:0);
  if(!world.blocked(p,x,z,p.height)){
   const floor=world.floor(x,z,p.y+PHYSICS.step+.01,1);
   const rise=Number.isFinite(floor)?Math.max(0,floor-p.y):0;
   const ceiling=rise?world.ceiling?.(x,z,p.y+p.height-.01,rise+.03):undefined;
   if((!Number.isFinite(floor)||floor<=p.y+PHYSICS.step)&&(!Number.isFinite(ceiling)||ceiling>=floor+p.height+.01)){
    p.x=x;p.z=z;if(p.grounded&&Number.isFinite(floor)&&floor>=p.y-.25)p.y=floor;
   }
  }
 }
 if(input.jump&&p.grounded){p.vy=5;p.grounded=false;}
 p.vy-=18*dt;let next=p.y+p.vy*dt;
 if(p.vy>0){const ceiling=world.ceiling?.(p.x,p.z,p.y+p.height-.01,next-p.y+.03);if(Number.isFinite(ceiling)&&next+p.height>=ceiling){next=Math.max(p.y,ceiling-p.height-.01);p.vy=0;}}
 const floor=world.floor(p.x,p.z,p.y+.46,Math.max(1,p.y-next+.5));
 if(p.vy<=0&&Number.isFinite(floor)&&next<=floor){
  if(p.vy< -10)p.health=Math.max(0,p.health-Math.round((-p.vy-10)*8));
  p.y=floor;p.vy=0;p.grounded=true;
 }else{p.y=next;p.grounded=false;}
 if(p.y< -1500)p.health=0;
}
