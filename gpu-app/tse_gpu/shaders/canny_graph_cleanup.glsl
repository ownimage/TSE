#version 430
layout(local_size_x=1) in;
layout(std430,binding=0) coherent buffer Flags { uint flags[]; };
layout(std430,binding=1) buffer State { uint state[]; };
layout(std430,binding=2) readonly buffer Work { uint work[]; };
layout(std430,binding=3) buffer Stack { uvec2 stack[]; };
layout(std430,binding=4) buffer Marks { uint marks[]; };
uniform ivec2 size;
uniform uint count;
uniform int mode;
const uint NIL=0xffffffffu;
// Java's actual neighbour stream: SW,S,SE,E,NE,N,NW,W in its Y-up grid.
const ivec2 offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(0,-1),ivec2(1,-1),ivec2(1,0),
    ivec2(1,1),ivec2(0,1),ivec2(-1,1),ivec2(-1,0));
const ivec2 bridge_offsets[8]=ivec2[8](ivec2(-1,-1),ivec2(-1,0),ivec2(-1,1),ivec2(0,-1),
    ivec2(0,1),ivec2(1,-1),ivec2(1,0),ivec2(1,1));
ivec2 point(uint i) { return ivec2(i%uint(size.x),i/uint(size.x)); }
uint index(ivec2 p) { return any(lessThan(p,ivec2(0)))||any(greaterThanEqual(p,size))?NIL:uint(p.x+p.y*size.x); }
uint neighbour(uint i,int d) { return index(point(i)+offsets[d]); }
bool edge(uint i) { return i!=NIL && (flags[i]&1u)!=0u; }
bool node(uint i) { return i!=NIL && (flags[i]&2u)!=0u; }
void classify(uint i) {
    if (i==NIL) return;
    uint transitions=0u;bool previous=edge(neighbour(i,7));
    for (int d=0;d<8;++d) { bool next=edge(neighbour(i,d));transitions+=uint(next!=previous);previous=next; }
    flags[i]=edge(i)?(transitions!=4u?3u:1u):0u;memoryBarrierBuffer();
}
bool eliminable(uint i) {
    if (!edge(i)) return false;
    // The source constants N/E/SW etc map to these actual stream indices.
    return (edge(neighbour(i,5))&&edge(neighbour(i,3))&&!edge(neighbour(i,0))) ||
           (edge(neighbour(i,3))&&edge(neighbour(i,1))&&!edge(neighbour(i,6))) ||
           (edge(neighbour(i,1))&&edge(neighbour(i,7))&&!edge(neighbour(i,4))) ||
           (edge(neighbour(i,7))&&edge(neighbour(i,5))&&!edge(neighbour(i,2)));
}
void removePixel(uint i) {
    flags[i]=0u;memoryBarrierBuffer();
    if (state[1]>=count) { state[4]=1u;return; }
    stack[state[1]++]=uvec2(i,0u);
}
void thin(uint i) { if (eliminable(i)) removePixel(i); }
void main() {
    if (mode==0) { state[0]=0u;state[1]=0u;state[2]=0u;state[3]=NIL;state[6]=0u;return; }
    // Exactly bounded continuation of the recursive Java mutation order.
    for (int event=0;event<4096;++event) {
        if (state[4]!=0u || state[2]!=0u) return;
        state[5]++;
        if (state[1]>0u) {
            uint top=state[1]-1u;uvec2 frame=stack[top];
            if (frame.y==16u) { stack[top].y=17u;thin(frame.x);continue; }
            if (frame.y==17u) { state[1]--;continue; }
            stack[top].y++;
            uint q=neighbour(frame.x,int(frame.y/2u));
            if ((frame.y&1u)==0u) thin(q);else classify(q);
            continue;
        }
        if (state[3]!=NIL) {
            for (int d=0;d<8;++d) classify(neighbour(state[3],d));
            state[3]=NIL;continue;
        }
        if (state[0]>=count) { state[2]=1u;return; }
        uint i=work[state[0]];
        if (mode==1) { state[0]++;thin(i); }
        else if (mode==2) { // thin neighbours of removed bridges, x-major order
            if ((marks[i]&1u)==0u) { state[0]++;continue; }
            uint d=state[6]++;if (state[6]==8u) { state[6]=0u;state[0]++; }
            thin(index(point(i)+bridge_offsets[d]));
        } else if (mode==3) { // collect bristles before mutating the edge map
            state[0]++;if (!node(i)) continue;
            for (int d=0;d<8;++d) {
                uint other=neighbour(i,d);if (!node(other) || (marks[other]&2u)!=0u) continue;
                bool unique=false;
                for (int k=0;k<8;++k) {
                    uint q=neighbour(i,k);
                    if (edge(q) && q!=other && any(greaterThan(abs(point(q)-point(other)),ivec2(1)))) unique=true;
                }
                if (!unique) marks[i]|=2u;
            }
        } else if (mode==4) {
            state[0]++;if ((marks[i]&2u)==0u) continue;
            state[3]=i;if (edge(i)) removePixel(i);
        } else if (mode==5) {
            state[0]++;flags[i]=1u;classify(i);
            if (state[1]>=count) { state[4]=1u;return; }
            stack[state[1]++]=uvec2(i,0u);
        }
    }
}
