(() => {
  'use strict';

  // Kubai UI icons. See licenses/KUBAI-LICENSE.txt.
  const icons = {
    "circle-chevron-right": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\" fill=\"#A8A8A8\"/><path d=\"M6.5 5L9.5 8L6.5 11\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.5\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></svg>",
    "home": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><g transform=\"translate(8 8) scale(1.083) translate(-8 -8)\"><path d=\"M6.091 3.289C6.879 2.501 7.379 2.001 8 2.001C8.621 2.001 9.121 2.501 9.909 3.289L13.473 6.853C13.69 7.07 13.848 7.228 13.924 7.412C14 7.595 14 7.818 14 8.126L14 10.4C14 11.886 14 12.828 13.414 13.414C12.828 14 11.886 14 10.4 14L5.6 14C4.114 14 3.172 14 2.586 13.414C2 12.828 2 11.886 2 10.4L2 8.126C2 7.818 2 7.595 2.076 7.412C2.152 7.228 2.31 7.07 2.527 6.853Z\" fill=\"#A8A8A8\"/><path d=\"M6.5 11C6.5 10.172 7.172 9.5 8 9.5L8 9.5C8.828 9.5 9.5 10.172 9.5 11L9.5 14L6.5 14Z\" fill=\"#252525\"/></g></svg>",
    "circle-chevron-down": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\" fill=\"#A8A8A8\"/><path d=\"M5 6.5L8 9.5L11 6.5\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.5\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></svg>",
    "settings": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M2.75 8A5.25 5.25 0 1 1 13.25 8A5.25 5.25 0 1 1 2.75 8ZM12.2 8C12.2 7.493 12.2 7.139 12.42 6.92C12.639 6.7 12.993 6.7 13.5 6.7L13.7 6.7C14.207 6.7 14.561 6.7 14.78 6.92C15 7.139 15 7.493 15 8L15 8C15 8.507 15 8.861 14.78 9.08C14.561 9.3 14.207 9.3 13.7 9.3L13.5 9.3C12.993 9.3 12.639 9.3 12.42 9.08C12.2 8.861 12.2 8.507 12.2 8ZM10.97 10.97C11.329 10.611 11.578 10.361 11.889 10.361C12.2 10.361 12.45 10.611 12.808 10.97L12.95 11.111C13.308 11.47 13.558 11.72 13.558 12.031C13.558 12.341 13.308 12.591 12.95 12.95L12.95 12.95C12.591 13.308 12.341 13.558 12.031 13.558C11.72 13.558 11.47 13.308 11.111 12.95L10.97 12.808C10.611 12.45 10.361 12.2 10.361 11.889C10.361 11.578 10.611 11.329 10.97 10.97ZM8 12.2C8.507 12.2 8.861 12.2 9.08 12.42C9.3 12.639 9.3 12.993 9.3 13.5L9.3 13.7C9.3 14.207 9.3 14.561 9.08 14.78C8.861 15 8.507 15 8 15L8 15C7.493 15 7.139 15 6.92 14.78C6.7 14.561 6.7 14.207 6.7 13.7L6.7 13.5C6.7 12.993 6.7 12.639 6.92 12.42C7.139 12.2 7.493 12.2 8 12.2ZM5.03 10.97C5.389 11.329 5.639 11.578 5.639 11.889C5.639 12.2 5.389 12.45 5.03 12.808L4.889 12.95C4.53 13.308 4.28 13.558 3.969 13.558C3.659 13.558 3.409 13.308 3.05 12.95L3.05 12.95C2.692 12.591 2.442 12.341 2.442 12.031C2.442 11.72 2.692 11.47 3.05 11.111L3.192 10.97C3.55 10.611 3.8 10.361 4.111 10.361C4.422 10.361 4.671 10.611 5.03 10.97ZM3.8 8C3.8 8.507 3.8 8.861 3.58 9.08C3.361 9.3 3.007 9.3 2.5 9.3L2.3 9.3C1.793 9.3 1.439 9.3 1.22 9.08C1 8.861 1 8.507 1 8L1 8C1 7.493 1 7.139 1.22 6.92C1.439 6.7 1.793 6.7 2.3 6.7L2.5 6.7C3.007 6.7 3.361 6.7 3.58 6.92C3.8 7.139 3.8 7.493 3.8 8ZM5.03 5.03C4.671 5.389 4.422 5.639 4.111 5.639C3.8 5.639 3.55 5.389 3.192 5.03L3.05 4.889C2.692 4.53 2.442 4.28 2.442 3.969C2.442 3.659 2.692 3.409 3.05 3.05L3.05 3.05C3.409 2.692 3.659 2.442 3.969 2.442C4.28 2.442 4.53 2.692 4.889 3.05L5.03 3.192C5.389 3.55 5.639 3.8 5.639 4.111C5.639 4.422 5.389 4.671 5.03 5.03ZM8 3.8C7.493 3.8 7.139 3.8 6.92 3.58C6.7 3.361 6.7 3.007 6.7 2.5L6.7 2.3C6.7 1.793 6.7 1.439 6.92 1.22C7.139 1 7.493 1 8 1L8 1C8.507 1 8.861 1 9.08 1.22C9.3 1.439 9.3 1.793 9.3 2.3L9.3 2.5C9.3 3.007 9.3 3.361 9.08 3.58C8.861 3.8 8.507 3.8 8 3.8ZM10.97 5.03C10.611 4.671 10.361 4.422 10.361 4.111C10.361 3.8 10.611 3.55 10.97 3.192L11.111 3.05C11.47 2.692 11.72 2.442 12.031 2.442C12.341 2.442 12.591 2.692 12.95 3.05L12.95 3.05C13.308 3.409 13.558 3.659 13.558 3.969C13.558 4.28 13.308 4.53 12.95 4.889L12.808 5.03C12.45 5.389 12.2 5.639 11.889 5.639C11.578 5.639 11.329 5.389 10.97 5.03Z\" fill=\"#A8A8A8\"/><path d=\"M5.75 8A2.25 2.25 0 1 1 10.25 8A2.25 2.25 0 1 1 5.75 8Z\" fill=\"#252525\"/></svg>",
    "chart-bar": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><g transform=\"translate(8 8) scale(1.083) translate(-8 -8)\"><path d=\"M2 9.167C2 8.557 2 8.086 2.293 7.793C2.586 7.5 3.057 7.5 3.667 7.5L3.667 7.5C4.276 7.5 4.748 7.5 5.04 7.793C5.333 8.086 5.333 8.557 5.333 9.167L5.333 12.333C5.333 12.943 5.333 13.414 5.04 13.707C4.748 14 4.276 14 3.667 14L3.667 14C3.057 14 2.586 14 2.293 13.707C2 13.414 2 12.943 2 12.333Z\" fill=\"#A8A8A8\"/><path d=\"M6.333 3.667C6.333 3.057 6.333 2.586 6.626 2.293C6.919 2 7.39 2 8 2L8 2C8.61 2 9.081 2 9.374 2.293C9.667 2.586 9.667 3.057 9.667 3.667L9.667 12.333C9.667 12.943 9.667 13.414 9.374 13.707C9.081 14 8.61 14 8 14L8 14C7.39 14 6.919 14 6.626 13.707C6.333 13.414 6.333 12.943 6.333 12.333Z\" fill=\"#252525\"/><path d=\"M10.667 6.667C10.667 6.057 10.667 5.586 10.96 5.293C11.252 5 11.724 5 12.333 5L12.333 5C12.943 5 13.414 5 13.707 5.293C14 5.586 14 6.057 14 6.667L14 12.333C14 12.943 14 13.414 13.707 13.707C13.414 14 12.943 14 12.333 14L12.333 14C11.724 14 11.252 14 10.96 13.707C10.667 13.414 10.667 12.943 10.667 12.333Z\" fill=\"#A8A8A8\"/></g></svg>",
    "sun": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M3.75 8A4.25 4.25 0 1 1 12.25 8A4.25 4.25 0 1 1 3.75 8Z\" fill=\"#A8A8A8\"/><path d=\"M13.25 8A0.875 0.875 0 1 1 15 8A0.875 0.875 0 1 1 13.25 8ZM7.125 14.125A0.875 0.875 0 1 1 8.875 14.125A0.875 0.875 0 1 1 7.125 14.125ZM1 8A0.875 0.875 0 1 1 2.75 8A0.875 0.875 0 1 1 1 8ZM7.125 1.875A0.875 0.875 0 1 1 8.875 1.875A0.875 0.875 0 1 1 7.125 1.875Z\" fill=\"#252525\"/><path d=\"M11.456 12.331A0.875 0.875 0 1 1 13.206 12.331A0.875 0.875 0 1 1 11.456 12.331ZM2.794 12.331A0.875 0.875 0 1 1 4.544 12.331A0.875 0.875 0 1 1 2.794 12.331ZM2.794 3.669A0.875 0.875 0 1 1 4.544 3.669A0.875 0.875 0 1 1 2.794 3.669ZM11.456 3.669A0.875 0.875 0 1 1 13.206 3.669A0.875 0.875 0 1 1 11.456 3.669Z\" fill=\"#252525\"/></svg>",
    "clock": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\" fill=\"#A8A8A8\"/><path d=\"M8 4.75V8\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.5\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/><path d=\"M8 8H10.5\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.5\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></svg>",
    "calendar": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><defs><mask id=\"calendar-gap2\" maskUnits=\"userSpaceOnUse\" x=\"-2\" y=\"-2\" width=\"20\" height=\"20\"><rect x=\"-2\" y=\"-2\" width=\"20\" height=\"20\" fill=\"#fff\"/><path d=\"M4.875 2.625C4.875 2.28 5.155 2 5.5 2L5.5 2C5.845 2 6.125 2.28 6.125 2.625L6.125 4.375C6.125 4.72 5.845 5 5.5 5L5.5 5C5.155 5 4.875 4.72 4.875 4.375ZM9.875 2.625C9.875 2.28 10.155 2 10.5 2L10.5 2C10.845 2 11.125 2.28 11.125 2.625L11.125 4.375C11.125 4.72 10.845 5 10.5 5L10.5 5C10.155 5 9.875 4.72 9.875 4.375Z\" fill=\"#000\" stroke=\"#000\" stroke-width=\"1.846\" stroke-linejoin=\"round\"/></mask></defs><g transform=\"translate(8 8) scale(1.083) translate(-8 -8)\"><g mask=\"url(#calendar-gap2)\"><path d=\"M2 8C2 6.143 2 4.964 2.732 4.232C3.464 3.5 4.643 3.5 6.5 3.5L9.5 3.5C11.357 3.5 12.536 3.5 13.268 4.232C14 4.964 14 6.143 14 8L14 9.5C14 11.357 14 12.536 13.268 13.268C12.536 14 11.357 14 9.5 14L6.5 14C4.643 14 3.464 14 2.732 13.268C2 12.536 2 11.357 2 9.5Z\" fill=\"#A8A8A8\"/></g><g mask=\"url(#calendar-gap2)\"><path d=\"M4.625 8.5A0.625 0.625 0 1 1 5.875 8.5A0.625 0.625 0 1 1 4.625 8.5ZM4.625 11.25A0.625 0.625 0 1 1 5.875 11.25A0.625 0.625 0 1 1 4.625 11.25ZM7.375 8.5A0.625 0.625 0 1 1 8.625 8.5A0.625 0.625 0 1 1 7.375 8.5ZM7.375 11.25A0.625 0.625 0 1 1 8.625 11.25A0.625 0.625 0 1 1 7.375 11.25ZM10.125 8.5A0.625 0.625 0 1 1 11.375 8.5A0.625 0.625 0 1 1 10.125 8.5ZM10.125 11.25A0.625 0.625 0 1 1 11.375 11.25A0.625 0.625 0 1 1 10.125 11.25Z\" fill=\"#252525\"/></g><path d=\"M4.875 2.625C4.875 2.28 5.155 2 5.5 2L5.5 2C5.845 2 6.125 2.28 6.125 2.625L6.125 4.375C6.125 4.72 5.845 5 5.5 5L5.5 5C5.155 5 4.875 4.72 4.875 4.375ZM9.875 2.625C9.875 2.28 10.155 2 10.5 2L10.5 2C10.845 2 11.125 2.28 11.125 2.625L11.125 4.375C11.125 4.72 10.845 5 10.5 5L10.5 5C10.155 5 9.875 4.72 9.875 4.375Z\" fill=\"#252525\"/></g></svg>",
    "globe": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><defs><clipPath id=\"globe-clip1\" clipPathUnits=\"userSpaceOnUse\"><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\"/></clipPath><clipPath id=\"globe-clip2\" clipPathUnits=\"userSpaceOnUse\"><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\"/></clipPath></defs><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\" fill=\"#A8A8A8\"/><g clip-path=\"url(#globe-clip1)\"><path d=\"M8 1.625A3 6.375 0 0 1 8 14.375A3 6.375 0 0 1 8 1.625Z\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></g><g clip-path=\"url(#globe-clip2)\"><path d=\"M1.625 8H14.375\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></g></svg>",
    "pause": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M1 8A7 7 0 1 1 15 8A7 7 0 1 1 1 8Z\" fill=\"#A8A8A8\"/><path d=\"M5.25 6C5.25 5.448 5.698 5 6.25 5L6.25 5C6.802 5 7.25 5.448 7.25 6L7.25 10C7.25 10.552 6.802 11 6.25 11L6.25 11C5.698 11 5.25 10.552 5.25 10Z\" fill=\"#252525\"/><path d=\"M8.75 6C8.75 5.448 9.198 5 9.75 5L9.75 5C10.302 5 10.75 5.448 10.75 6L10.75 10C10.75 10.552 10.302 11 9.75 11L9.75 11C9.198 11 8.75 10.552 8.75 10Z\" fill=\"#252525\"/></svg>",
    "moon": "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 16 16\" width=\"20\" height=\"20\"><path d=\"M6.921 1.084A7 7 0 1 0 14.916 9.079A0.5 0.5 0 0 0 14.07 8.648A4.75 4.75 0 0 1 7.352 1.93A0.5 0.5 0 0 0 6.921 1.084Z\" fill=\"#A8A8A8\"/><path d=\"M3.75 9.5A4.5 4.5 0 0 0 6.5 12.25\" fill=\"none\" stroke=\"#252525\" stroke-width=\"1.25\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/></svg>"
  };
  let serial = 0;

  function paint(target, name) {
    if (!Object.hasOwn(icons, name)) return;
    if (target.firstElementChild?.dataset.glyph === name) return;
    const id = 'visy-' + (++serial);
    const glyph = document.createElement('span');
    glyph.className = 'ui-icon';
    glyph.dataset.glyph = name;
    glyph.setAttribute('aria-hidden', 'true');
    // Only trusted local SVGs are used. Give repeated glyphs unique gradient IDs.
    glyph.innerHTML = icons[name]
      .replace(/id="([^"]+)"/g, (_, x) => 'id="' + x + '-' + id + '"')
      .replace(/url\(#([^)]+)\)/g, (_, x) => 'url(#' + x + '-' + id + ')');
    target.replaceChildren(glyph);
  }

  window.paintVisyIcons = (root = document) => {
    const english = document.documentElement.lang === 'en';
    const dark = document.documentElement.dataset.theme === 'dark';
    root.querySelectorAll('[data-icon]').forEach(n => paint(n, n.dataset.icon));
    root.querySelectorAll('.chev').forEach(n => paint(n, 'circle-chevron-down'));
    root.querySelectorAll('[data-theme-toggle]').forEach(n => {
      paint(n, dark ? 'sun' : 'moon');
      n.setAttribute('aria-label', english ? 'Switch Theme' : '切换明暗主题');
    });
    root.querySelectorAll('[data-lang]').forEach(n => {
      const value = english ? '中文' : 'English';
      if (n.textContent !== value) n.textContent = value;
      n.setAttribute('aria-label', english ? '切换到中文' : 'Switch to English');
    });
  };

  // Decorative circuit. The canvas cannot intercept clicks or touch gestures.
  function startCircuit(canvas){
    const ctx=canvas.getContext('2d');
    if(!ctx)return;
    const reduced=matchMedia('(prefers-reduced-motion: reduce)');
    const clamp=n=>Math.max(0,Math.min(1,n));
    const pointer={x:0,y:0,inside:false};
    const dx=7,dy=9;
    let width=0,height=0,cells=[],nodes=[],visible=false,frame=0,last=0,time=0;
    let hover=0,aimX=0,aimY=0,ink,accent;
    const action=canvas.parentElement.querySelector('.check-actions button');
    if(!action)return;
    let originX=0,originY=0,above=false;
    function theme(){
      const palette=getComputedStyle(canvas);
      ink=palette.getPropertyValue('--pixel').trim();
      accent=palette.getPropertyValue('--spark').trim();
      if(visible&&!document.hidden)draw(0);
    }
    function layout(){
      width=canvas.clientWidth;
      height=canvas.clientHeight;
      if(!width||!height)return;
      const scale=Math.min(2,devicePixelRatio||1);
      canvas.width=Math.round(width*scale);
      canvas.height=Math.round(height*scale);
      ctx.setTransform(scale,0,0,scale,0,0);
      let seed=4819;
      function random(){
        seed=(Math.imul(seed,1664525)+1013904223)>>>0;
        return seed/4294967296;
      }
      cells=[];
      for(let y=dy/2;y<height;y+=dy){
        for(let x=dx/2;x<width;x+=dx){
          const patch=Math.sin(x*.033+y*.021)+.74*Math.cos(y*.072-x*.016)
            +.63*Math.sin(x*.061-y*.056)+.9*(random()-.5);
          cells.push({x,y,patch,phase:random()*6.283,frequency:.36+random()*.45,weight:.32+random()*.68});
        }
      }
      const bounds=canvas.getBoundingClientRect();
      const button=action.getBoundingClientRect();
      // Beside the action on desktop, just above it when the action wraps.
      above=button.top-bounds.top>height*.5;
      originX=above?button.right-bounds.left-36:button.left-bounds.left-38;
      originY=above?button.top-bounds.top-31:button.top-bounds.top+button.height/2;
      if(!button.width){
        originX=width*.78;
        originY=height*.5;
      }
      const anchors=above
        ? [[.41,.15],[.65,.42],[.91,.12]]
        : [[.20,.67],[.35,.15],[.52,.82],[.68,.17],[.94,.83]];
      nodes=anchors.map(([x,y])=>[x*width,y*height]);
      hover=0;
      pointer.inside=false;
      draw(0);
    }

    // The countdown text and the action keep their native behavior.
    canvas.parentElement.addEventListener('pointermove',e=>{
      if(reduced.matches||e.pointerType==='touch'||e.target.closest('button,.check-actions,.check-copy')){
        pointer.inside=false;
        return;
      }
      const rect=canvas.getBoundingClientRect();
      pointer.x=e.clientX-rect.left;
      pointer.y=e.clientY-rect.top;
      pointer.inside=pointer.x>=0&&pointer.x<width&&pointer.y>=0&&pointer.y<height;
    },{passive:true});
    function leave(){pointer.inside=false}
    canvas.parentElement.addEventListener('pointerleave',leave);
    canvas.parentElement.addEventListener('pointercancel',leave);

    function draw(dt){
      if(!width||!height)return;
      const t=reduced.matches?2:time;
      const ease=dt?1-Math.exp(-dt*(pointer.inside?18:5)):1;
      hover+=((pointer.inside?1:0)-hover)*(dt?1-Math.exp(-dt*8):1);
      const angle=t*.60;
      const restX=originX+(above?15:12)*Math.sin(angle);
      const restY=originY+(above?9:18)*Math.cos(angle);
      aimX+=((pointer.inside?pointer.x:restX)-aimX)*ease;
      aimY+=((pointer.inside?pointer.y:restY)-aimY)*ease;
      ctx.clearRect(0,0,width,height);
      ctx.fillStyle=ink;
      for(const {x,y,patch,phase,frequency,weight} of cells){
        const density=clamp(.59+patch*.66+.28*Math.sin(x*.017+y*.027+t*.23));
        const pulse=.5+.5*Math.sin(phase+t*frequency);
        const near=hover*clamp(1-((x-aimX)**2+(y-aimY)**2)/10000)**2;
        // The pointer lights a local cluster without speeding up the ambient pulses.
        ctx.globalAlpha=weight*(.025+density*(.14+.30*pulse**12)+near*(.30+.20*pulse));
        ctx.fillRect(x-1.8,y-2.7,3.6,5.4);
      }
      // Keep the outer two currents visible above and below the actions.
      ctx.fillStyle=accent;
      for(let i=0;i<3;i++){
        const u=(t*(.091+i*.012)+.17+i*.33)%1;
        const x=width*(i===1 ? .75-u*.63 : .16+u*.84);
        const y=dy*(.5+Math.floor(height*(.16+i*.33)/dy));
        const fade=Math.sin(u*Math.PI)**2;
        for(let n=-3;n<=3;n++){
          const cellX=(Math.floor(x/dx)+n+.5)*dx;
          ctx.globalAlpha=fade*.61*Math.exp(-(((cellX-x)/12)**2));
          ctx.fillRect(cellX-1.25,y-3,2.5,6);
        }
      }
      ctx.lineWidth=.9;
      ctx.strokeStyle=ink;
      ctx.globalAlpha=.21+hover*.19;
      ctx.beginPath();
      for(const [x,y] of nodes){
        ctx.moveTo(x,y);
        ctx.lineTo(aimX,aimY);
      }
      ctx.stroke();
      for(const [i,[x,y]] of nodes.entries()){
        ctx.globalAlpha=.38+hover*.24;
        ctx.strokeRect(x-4,y-4,8,8);
        if(hover>.01){
          const progress=(t*.45+i*.31)%1;
          ctx.globalAlpha=hover*.88*Math.sin(progress*Math.PI);
          ctx.fillRect(aimX+(x-aimX)*progress-1.5,aimY+(y-aimY)*progress-1.5,3,3);
        }
      }
      const half=6+hover*3;
      ctx.strokeStyle=accent;
      ctx.globalAlpha=.45+hover*.37;
      ctx.strokeRect(aimX-half,aimY-half,half*2,half*2);
      ctx.fillRect(aimX-2,aimY-2,4,4);
    }
    function tick(now){
      const elapsed=now-last;
      if(elapsed>=(pointer.inside ? 15 : 40)){
        const dt=Math.min(elapsed/1000,.08);
        time+=dt;
        draw(dt);
        last=now;
      }
      frame=requestAnimationFrame(tick);
    }
    function update(){
      cancelAnimationFrame(frame);
      leave();
      if(!visible||document.hidden)return;
      last=performance.now();
      draw(0);
      if(!reduced.matches)frame=requestAnimationFrame(tick);
    }
    theme();
    const resize=new ResizeObserver(layout);
    resize.observe(canvas);
    resize.observe(action);
    new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;update()}).observe(canvas);
    new MutationObserver(theme).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
    reduced.addEventListener('change',update);
    document.addEventListener('visibilitychange',update);
  }


  function startPagePixels(canvas){
    const ctx=canvas.getContext('2d');
    if(!ctx)return;
    const reduced=matchMedia('(prefers-reduced-motion: reduce)');
    let visible=false,frame=0,last=0,columns=[],ink;
    function theme(){
      ink=getComputedStyle(canvas).getPropertyValue('--pixel').trim();
      update();
    }
    function draw(t){
      const h=canvas.height;
      ctx.clearRect(0,0,canvas.width,h);
      ctx.fillStyle=ink;
      // A rolling edge and a second wave of light cross the fixed square grid.
      for(const {x,base,cells} of columns){
        const crest=h*(base+.13*Math.sin(x*.017-t*.92)+.07*Math.cos(x*.029+t*.64));
        const front=x*.021-t*1.36+1.15*Math.cos(x*.009+t*.64);
        for(const {d,weight,phase,speed} of cells){
          if(d>=crest)break;
          const depth=1-d/crest;
          const wave=(.5+.5*Math.cos(front-d*.039))**3;
          const spark=(.5+.5*Math.sin(phase+t*speed))**6;
          const energy=.59*wave+.41*spark;
          ctx.globalAlpha=weight*depth*(.065+.53*energy);
          const size=energy>.43?4:3;
          ctx.fillRect(x,h-d,size,size);
        }
      }
    }
    function tick(now){
      if(now-last>=48){
        draw(now/1000);
        last=now;
      }
      frame=requestAnimationFrame(tick);
    }
    function update(){
      cancelAnimationFrame(frame);
      if(!visible||document.hidden||!columns.length)return;
      last=performance.now();
      draw(reduced.matches?0:last/1000);
      if(!reduced.matches)frame=requestAnimationFrame(tick);
    }
    function layout(){
      const w=canvas.clientWidth,h=canvas.clientHeight;
      if(!w||!h)return;
      canvas.width=w;canvas.height=h;
      const step=w<540?7:9;
      let seed=4819;
      function random(){
        seed=(Math.imul(seed,1664525)+1013904223)>>>0;
        return seed/4294967296;
      }
      columns=[];
      for(let x=3;x<=w-4;x+=step){
        const edge=Math.max(0,1-Math.min(x,w-x)/Math.min(290,w*.4));
        const base=.45+.32*edge;
        const cells=[];
        for(let d=5;d<h*(base+.2);d+=step){
          if(random()>.86-.42*d/h)continue;
          cells.push({d,weight:(.43+.57*random())*(.75+.25*edge),phase:random()*Math.PI*2,speed:.75+random()*.85});
        }
        columns.push({x,base,cells});
      }
      update();
    }
    const main=canvas.parentElement;
    new ResizeObserver(()=>{canvas.style.width=main.clientWidth+'px'}).observe(main);
    new ResizeObserver(layout).observe(canvas);
    new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;update()}).observe(canvas);
    theme();
    new MutationObserver(theme).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
    reduced.addEventListener('change',update);
    document.addEventListener('visibilitychange',update);
  }
  window.setupVisyEffects = () => {
    window.paintVisyIcons();
    document.querySelectorAll('.pixel-scene').forEach(startCircuit);
    document.querySelectorAll('.page-pixels').forEach(startPagePixels);
  };
})();
