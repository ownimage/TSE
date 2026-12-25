#version 430
in vec4 color;
in vec2 disc;
out vec4 frag;
void main() {if(dot(disc,disc)>1.) discard;frag=color;}
