import {useContext,type ReactNode} from 'react';
import {createPortal} from 'react-dom';
import {PageActionsContext} from './pageActionsContext';
export default function PageActions({children}:{children:ReactNode}){const target=useContext(PageActionsContext);return target?createPortal(children,target):null;}
